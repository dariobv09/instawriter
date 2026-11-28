-- InstaWriter: ampliar el límite de fichas por biblioteca de 6 a 7 páginas.
-- Ejecutar una vez en Supabase SQL Editor.
begin;

alter table public.sample_sheets
  drop constraint if exists sample_sheets_sheet_number_check;

alter table public.sample_sheets
  add constraint sample_sheets_sheet_number_check
  check (sheet_number between 1 and 7);

commit;
