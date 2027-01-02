-- P1-13. Terapkan sesudah Fase 1A.4. Kebijakan api_tenant berlaku untuk baca dan tulis.
begin;
set local search_path = pg_catalog;
set local lock_timeout = '3s';

do $$
begin
    if not exists (select from pg_class where oid = 'public.suppliers'::regclass
                   and relrowsecurity and relforcerowsecurity)
       or not exists (select from pg_policy where polrelid = 'public.suppliers'::regclass
                      and polname = 'api_tenant' and polcmd = '*'
                      and 'mp_api'::regrole = any(polroles)
                      and polqual is not null and polwithcheck is not null) then
        raise exception 'SUPPLIER_RLS_REQUIRED';
    end if;
end
$$;

-- Tujuan simulasi untuk penawaran baru. Referensi tujuan lama tidak diubah.
alter table public.suppliers alter column destination_ref set default 'mock';
grant select (version),
      insert (workshop_id, name, fabric_type, width_cm, price_per_m, is_regular),
      update (name, fabric_type, width_cm, price_per_m, is_regular, active)
    on public.suppliers to mp_api;

do $$
begin
    if has_column_privilege('mp_api','public.suppliers','destination_ref','SELECT,INSERT,UPDATE')
       or has_column_privilege('mp_api','public.suppliers','workshop_id','UPDATE')
       or has_column_privilege('mp_api','public.suppliers','version','INSERT,UPDATE')
       or has_table_privilege('mp_api','public.suppliers','DELETE,TRUNCATE') then
        raise exception 'SUPPLIER_PRIVILEGE_TOO_BROAD';
    end if;
end
$$;
commit;
