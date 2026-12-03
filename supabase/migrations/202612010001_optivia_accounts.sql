begin;

do $$
begin
    if not exists (select 1 from pg_roles where rolname = 'optivia_api') then
        create role optivia_api nologin noinherit nobypassrls;
    end if;
end $$;

create table public.optivia_profiles (
    user_id uuid primary key references auth.users(id) on delete cascade,
    display_name text not null default '' check (char_length(display_name) <= 80)
);

create table public.optivia_jobs (
    id text primary key check (id ~ '^[0-9a-f]{32}$'),
    owner_id uuid not null references auth.users(id) on delete cascade,
    name text,
    result jsonb,
    hidden_at timestamptz,
    created_at timestamptz not null default now(),
    unique (id, owner_id)
);
create index optivia_jobs_owner_created on public.optivia_jobs (owner_id, created_at desc);

create table public.optivia_editor_exports (
    id text primary key check (id ~ '^[0-9a-f]{32}$'),
    job_id text not null,
    clip_index integer not null check (clip_index between 1 and 5),
    owner_id uuid not null,
    foreign key (job_id, owner_id)
        references public.optivia_jobs (id, owner_id) on delete cascade
);

alter table public.optivia_profiles enable row level security;
alter table public.optivia_jobs enable row level security;
alter table public.optivia_editor_exports enable row level security;
alter table public.optivia_profiles force row level security;
alter table public.optivia_jobs force row level security;
alter table public.optivia_editor_exports force row level security;

revoke all on public.optivia_profiles, public.optivia_jobs, public.optivia_editor_exports
    from public, anon, authenticated;
grant usage on schema public to optivia_api;
grant select, insert, update on public.optivia_profiles to optivia_api;
grant select, insert, update, delete on public.optivia_jobs to optivia_api;
grant select, insert on public.optivia_editor_exports to optivia_api;

create policy optivia_profiles_owner on public.optivia_profiles to optivia_api
    using (user_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid)
    with check (user_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid);
create policy optivia_jobs_owner on public.optivia_jobs to optivia_api
    using (owner_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid)
    with check (owner_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid);
create policy optivia_exports_owner on public.optivia_editor_exports to optivia_api
    using (owner_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid)
    with check (owner_id = nullif(current_setting('request.jwt.claim.sub', true), '')::uuid);

commit;
