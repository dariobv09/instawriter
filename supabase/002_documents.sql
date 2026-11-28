-- InstaWriter: segunda migración para documentos PDF y su almacenamiento privado.
-- Ejecutar una vez en Supabase SQL Editor después de 001_base_sin_pdf.sql.
begin;

create table if not exists public.documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  library_id uuid not null,
  title text not null default 'Documento' check (length(title) between 1 and 150),
  text_content text not null check (length(text_content) between 1 and 50000),
  settings_json jsonb not null default '{}'::jsonb,
  status text not null default 'queued' check (status in ('queued', 'processing', 'ready', 'failed')),
  pdf_path text unique,
  page_count integer check (page_count is null or page_count > 0),
  error_code text,
  created_at timestamptz not null default now(),
  foreign key (library_id, user_id) references public.handwriting_libraries(id, user_id) on delete cascade,
  check (
    pdf_path is null
    or (
      split_part(pdf_path, '/', 1) = user_id::text
      and split_part(pdf_path, '/', 2) = library_id::text
    )
  )
);

create index if not exists documents_owner on public.documents(user_id, created_at desc);
create index if not exists documents_library on public.documents(library_id);

alter table public.documents enable row level security;

revoke all on public.documents from anon, authenticated;
grant select on public.documents to authenticated;
grant all on public.documents to service_role;

drop policy if exists own_documents_read on public.documents;
create policy own_documents_read on public.documents
  for select to authenticated
  using (user_id = (select auth.uid()));

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('documents', 'documents', false, 52428800, array['application/pdf'])
on conflict (id) do nothing;

drop policy if exists instawriter_private_documents_read on storage.objects;
create policy instawriter_private_documents_read on storage.objects
  for select to authenticated
  using (bucket_id = 'documents' and (storage.foldername(name))[1] = (select auth.uid()::text));

commit;
