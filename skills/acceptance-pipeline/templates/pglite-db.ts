// Template: copy into the repo's acceptance support folder and adjust MIGRATIONS and PLATFORM.
// Local stand-in for Supabase: an in-process Postgres (PGlite) with the repo's real migrations applied.
// Only the Supabase platform surface the migrations touch is faked below (roles, auth.uid, realtime).
// Part of the contract harness: changes need a `task:dsl` PR and owner approval (see SKILL.md section 4).
// Works under the repo's default jsdom environment. Open one database per test file; it takes about a second.
// Limit: one connection, so concurrent-transaction behaviour (row locks racing) cannot be observed here.
import { PGlite } from "@electric-sql/pglite";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

// Directory of plain .sql migrations, applied in filename order. Adjust to the repo.
const MIGRATIONS = join(__dirname, "../../../../migrations");

const PLATFORM = `
CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN; CREATE ROLE service_role NOLOGIN BYPASSRLS;
GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role;
-- Supabase grants every new public object to the API roles by default; the migrations' REVOKEs exist to undo that.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON SEQUENCES TO anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON FUNCTIONS TO anon, authenticated, service_role;
CREATE SCHEMA auth; GRANT USAGE ON SCHEMA auth TO anon, authenticated, service_role;
CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('request.jwt.claim.sub', true), '')::uuid $$;
GRANT EXECUTE ON FUNCTION auth.uid() TO anon, authenticated, service_role;
CREATE SCHEMA realtime; GRANT USAGE ON SCHEMA realtime TO anon, authenticated;
CREATE TABLE realtime.messages(id serial, topic text, payload jsonb); ALTER TABLE realtime.messages ENABLE ROW LEVEL SECURITY;
GRANT SELECT ON realtime.messages TO anon, authenticated;
CREATE FUNCTION realtime.topic() RETURNS text LANGUAGE sql STABLE AS $$ SELECT nullif(current_setting('realtime.topic', true), '') $$;
CREATE FUNCTION realtime.send(payload jsonb, event text, topic text, private boolean DEFAULT true) RETURNS void LANGUAGE sql AS $$ INSERT INTO realtime.messages(topic,payload) VALUES(topic,payload) $$;
`;

export type Role = "anon" | "authenticated" | "service_role";

/** One caller of the database: an anonymous visitor, a signed-in player, or the server's privileged client. */
export interface Caller {
  query<T = Record<string, unknown>>(sql: string, params?: unknown[]): Promise<T[]>;
  /** Scalar RPCs only. Arrays default to JSONB; name SQL array arguments explicitly. */
  rpc<T = unknown>(
    fn: string,
    args?: Record<string, unknown>,
    arrayTypes?: Record<string, string>,
  ): Promise<T>;
}

export interface TestDb {
  anon: Caller;
  /** A signed-in player. `uid` is what `auth.uid()` returns inside the database. */
  user(uid: string): Caller;
  /** The server-side privileged client (`supabaseAdmin`). */
  service: Caller;
  /** Direct superuser access for arranging state a test could not reach through the API (e.g. back-dating a row). */
  admin: PGlite;
  close(): Promise<void>;
}

/** Fresh database with every migration applied in order. */
export async function openTestDb(): Promise<TestDb> {
  const pg = new PGlite();
  await pg.exec(PLATFORM);
  const files = readdirSync(MIGRATIONS)
    .filter((f) => f.endsWith(".sql"))
    .sort();
  for (const f of files) await pg.exec(readFileSync(join(MIGRATIONS, f), "utf8"));

  let tail: Promise<unknown> = Promise.resolve();
  const exclusive = <T>(fn: () => Promise<T>): Promise<T> => {
    const run = tail.then(fn, fn);
    tail = run.catch(() => undefined);
    return run;
  };

  const caller = (role: Role, uid: string | null): Caller => {
    // set_config, SET ROLE, the query and RESET ROLE share one connection: run each caller's whole sequence alone, so
    // overlapping callers (Promise.all) can never run a statement under another caller's role or user.
    const query: Caller["query"] = (sql, params = []) =>
      exclusive(async () => {
        await pg.query("SELECT set_config('request.jwt.claim.sub', $1, false)", [uid ?? ""]);
        await pg.exec(`SET ROLE ${role}`);
        try {
          const result = await pg.query(sql, params);
          return result.rows as never;
        } finally {
          await pg.exec("RESET ROLE");
        }
      });
    return {
      query,
      async rpc(fn, args = {}, arrayTypes = {}) {
        const names = Object.keys(args);
        if (![fn, ...names].every((name) => /^[a-z_][a-z0-9_]*$/.test(name)))
          throw new Error("Use query() for quoted identifiers");
        const signatures = await query<{ scalar: boolean }>(
          `SELECT NOT p.proretset AND t.typtype <> 'c' AND t.typname <> 'record' AS scalar
             FROM pg_proc p JOIN pg_type t ON t.oid = p.prorettype
            WHERE p.pronamespace = 'public'::regnamespace AND p.proname = $1`,
          [fn],
        );
        if (signatures.length !== 1 || !signatures[0]?.scalar)
          throw new Error("Use query() for overloaded, set or table RPCs");
        const values: unknown[] = [];
        const params = names.map((name, i) => {
          const value = args[name];
          const arrayType = Object.hasOwn(arrayTypes, name) ? arrayTypes[name] : undefined;
          if (arrayType !== undefined && !/^[a-z_][a-z0-9_]*\[\]$/.test(arrayType))
            throw new Error("Expected an SQL array type, e.g. uuid[]");
          const json = !arrayType && value !== null && typeof value === "object";
          values.push(json ? JSON.stringify(value) : value);
          const cast = arrayType ? `::${arrayType}` : json ? "::jsonb" : "";
          return `${name} => $${i + 1}${cast}`;
        });
        const rows = await query<Record<string, unknown>>(
          `SELECT public.${fn}(${params.join(", ")}) AS result`,
          values,
        );
        return rows[0]?.["result"] as never;
      },
    };
  };

  return {
    anon: caller("anon", null),
    user: (uid) => caller("authenticated", uid),
    service: caller("service_role", null),
    admin: pg,
    close: () => pg.close(),
  };
}
