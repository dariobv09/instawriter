-- InstaWriter: base inicial, sin documentos PDF ni pagos.
-- Ejecutar una vez en SQL Editor. Si ya existen estas tablas, revisar antes.
-- Transaccion: cualquier error revierte este bloque completo.
begin;

create table public.profiles (
  id uuid primary key references auth.users(id) on delete cascade,
  policy_version text,
  policy_accepted_at timestamptz,
  created_at timestamptz not null default now()
);
create table public.handwriting_libraries (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade default auth.uid(),
  name text not null default 'Mi letra' check (length(name) between 1 and 100),
  status text not null default 'draft' check (status in ('draft','queued','processing','ready','needs_review','failed')),
  storage_path text,
  created_at timestamptz not null default now(),
  unique(id,user_id)
);
create table public.sample_sheets (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
  library_id uuid not null,
  sheet_number smallint not null check(sheet_number between 1 and 6),
  storage_path text not null unique,
  status text not null default 'uploaded' check(status in ('uploaded','processing','accepted','needs_review','failed')),
  review_notes text,
  created_at timestamptz not null default now(),
  foreign key(library_id,user_id) references public.handwriting_libraries(id,user_id) on delete cascade,
  unique(library_id,sheet_number),
  unique(id,library_id,user_id),
  check(split_part(storage_path,'/',1)=user_id::text and split_part(storage_path,'/',2)=library_id::text)
);
create table public.glyph_samples (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  library_id uuid not null,
  sheet_id uuid not null,
  text text not null,
  variant integer not null check(variant >= 0),
  vector_path text not null,
  metrics jsonb not null default '{}'::jsonb,
  quality_status text not null check(quality_status in ('accepted','excluded','needs_review')),
  foreign key(sheet_id,library_id,user_id) references public.sample_sheets(id,library_id,user_id) on delete cascade
);
create table public.processing_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  library_id uuid not null,
  status text not null default 'queued' check(status in ('queued','processing','completed','failed')),
  progress smallint not null default 0 check(progress between 0 and 100),
  attempts integer not null default 0 check(attempts >= 0),
  error_code text,
  created_at timestamptz not null default now(),
  completed_at timestamptz,
  foreign key(library_id,user_id) references public.handwriting_libraries(id,user_id) on delete cascade
);
create unique index one_active_job_per_library on public.processing_jobs(library_id) where status in ('queued','processing');
create index libraries_owner on public.handwriting_libraries(user_id);
create index sheets_owner on public.sample_sheets(user_id);
create index glyphs_owner on public.glyph_samples(user_id);
create index jobs_owner on public.processing_jobs(user_id);

alter table public.profiles enable row level security;
alter table public.handwriting_libraries enable row level security;
alter table public.sample_sheets enable row level security;
alter table public.glyph_samples enable row level security;
alter table public.processing_jobs enable row level security;

revoke all on public.profiles, public.handwriting_libraries, public.sample_sheets, public.glyph_samples, public.processing_jobs from anon, authenticated;
grant select on public.profiles, public.handwriting_libraries, public.sample_sheets, public.glyph_samples, public.processing_jobs to authenticated;
grant insert(id,policy_version,policy_accepted_at), update(policy_version,policy_accepted_at) on public.profiles to authenticated;
grant insert(name), update(name) on public.handwriting_libraries to authenticated;
-- Fotos, tareas y resultados se registran desde el servidor tras validarlos.
grant all on public.profiles, public.handwriting_libraries, public.sample_sheets, public.glyph_samples, public.processing_jobs to service_role;

create policy own_profile_read on public.profiles for select to authenticated using(id=(select auth.uid()));
create policy own_profile_create on public.profiles for insert to authenticated with check(id=(select auth.uid()));
create policy own_profile_update on public.profiles for update to authenticated using(id=(select auth.uid())) with check(id=(select auth.uid()));
create policy own_library_read on public.handwriting_libraries for select to authenticated using(user_id=(select auth.uid()));
create policy own_library_create on public.handwriting_libraries for insert to authenticated with check(user_id=(select auth.uid()));
create policy own_library_rename on public.handwriting_libraries for update to authenticated using(user_id=(select auth.uid())) with check(user_id=(select auth.uid()));
create policy own_sheets_read on public.sample_sheets for select to authenticated using(user_id=(select auth.uid()));
create policy own_glyphs_read on public.glyph_samples for select to authenticated using(user_id=(select auth.uid()));
create policy own_jobs_read on public.processing_jobs for select to authenticated using(user_id=(select auth.uid()));

-- Ambos buckets privados. Sin permisos de escritura directa desde el navegador:
-- el backend validara la sesion, el propietario y los archivos antes de guardarlos.
insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values ('samples','samples',false,15728640,array['image/jpeg','image/png','image/webp']),
       ('libraries','libraries',false,52428800,array['application/json','image/svg+xml','application/zip']);
create policy instawriter_private_files_read on storage.objects for select to authenticated
using(bucket_id in ('samples','libraries') and (storage.foldername(name))[1]=(select auth.uid()::text));
commit;
