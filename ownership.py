"""PostgreSQL resource ownership. Every runtime query is scoped to an authenticated user."""
import os
from functools import lru_cache
from uuid import UUID

import psycopg
from fastapi import HTTPException
from psycopg.types.json import Jsonb


class PostgresOwnership:
    def __init__(self, dsn):
        self.dsn = dsn

    def query(self, sql, *params, user, rows=False):
        try:
            with psycopg.connect(self.dsn, connect_timeout=5) as connection:
                connection.execute("select set_config('statement_timeout', '5000', true)")
                connection.execute("select set_config('request.jwt.claim.sub', %s, true)", (user,))
                cursor = connection.execute(sql, params)
                return cursor.fetchall() if rows else cursor.rowcount
        except psycopg.Error as error:
            raise HTTPException(503, "Account data is temporarily unavailable") from error

    def profile(self, user):
        rows = self.query("select display_name from public.optivia_profiles where user_id=%s",
                          user, user=user, rows=True)
        return {"display_name": rows[0][0] if rows else ""}

    def update_profile(self, user, display_name):
        self.query("""insert into public.optivia_profiles (user_id, display_name) values (%s, %s)
            on conflict (user_id) do update set display_name=excluded.display_name""",
                   user, display_name, user=user)
        return {"display_name": display_name}

    def create(self, user, job):
        self.query("insert into public.optivia_jobs (id, owner_id) values (%s, %s)", job, user, user=user)

    def complete(self, user, job, name, result):
        self.query("update public.optivia_jobs set name=%s, result=%s where id=%s and owner_id=%s",
                   name, Jsonb(result), job, user, user=user)

    def remove_unsubmitted(self, user, job):
        self.query("delete from public.optivia_jobs where id=%s and owner_id=%s and result is null",
                   job, user, user=user)

    def owns(self, user, job):
        return bool(self.query("select 1 from public.optivia_jobs where id=%s and owner_id=%s",
                               job, user, user=user, rows=True))

    def completed(self, user, job):
        rows = self.query("select result from public.optivia_jobs where id=%s and owner_id=%s",
                          job, user, user=user, rows=True)
        return rows[0][0] if rows else None

    def projects(self, user):
        rows = self.query("""select name, result from public.optivia_jobs
            where owner_id=%s and result is not null and hidden_at is null
            order by created_at desc""", user, user=user, rows=True)
        return [{"name": name, "result": result} for name, result in rows]

    def hide(self, user, job):
        return self.query("""update public.optivia_jobs set hidden_at=now()
            where id=%s and owner_id=%s and result is not null""", job, user, user=user) > 0

    def add_export(self, user, job, index, token):
        self.query("insert into public.optivia_editor_exports (id, job_id, clip_index, owner_id) values (%s, %s, %s, %s)",
                   token, job, index, user, user=user)

    def owns_export(self, user, job, index, token):
        return bool(self.query("""select 1 from public.optivia_editor_exports
            where id=%s and job_id=%s and clip_index=%s and owner_id=%s""",
                               token, job, index, user, user=user, rows=True))


@lru_cache(maxsize=1)
def get_store():
    dsn = os.getenv("OPTIVIA_DATABASE_URL")
    if not dsn:
        raise HTTPException(503, "Account data is not configured")
    return PostgresOwnership(dsn)


def valid_job_id(job):
    try:
        return len(job) == 32 and UUID(job).hex == job
    except ValueError:
        return False


def require_job(store, user, job):
    if not valid_job_id(job) or not store.owns(user, job):
        raise HTTPException(404, "Job not found; server may have restarted")
