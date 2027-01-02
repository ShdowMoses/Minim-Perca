-- Minim-Perca | Fase 1A.4 | PostgreSQL 17 | sekali, sebelum deployment pertama.
-- Wajib dijalankan oleh operator tepercaya. Tidak membuat LOGIN, password, pengguna
-- Auth, seed atau Storage policy. Baca ../README.md untuk kontrak transaksi.
begin;
set local search_path = pg_catalog;
-- Trigger lintas layanan harus dapat membatalkan pekerjaan di bawah FORCE RLS.
do $$
begin
    if not exists (select from pg_roles where rolname = current_user and (rolbypassrls or rolsuper)) then
        raise exception 'TRUSTED_MIGRATOR_REQUIRED';
    end if;
end
$$;
create role mp_onboard nologin nobypassrls;
create role mp_api nologin nobypassrls;
create role mp_jobs nologin nobypassrls;
create schema mp_private;
revoke all on schema mp_private from public, anon, authenticated, service_role;
grant usage on schema mp_private to mp_api, mp_jobs, mp_onboard;
-- Biasanya public sudah mewariskan USAGE. Periksa juga instalasi yang diperketat.
do $$
begin
    if not has_schema_privilege('mp_api','public','usage')
        or not has_schema_privilege('mp_jobs','public','usage') then
        grant usage on schema public to mp_api, mp_jobs;
        if not has_schema_privilege('mp_api','public','usage')
            or not has_schema_privilege('mp_jobs','public','usage') then
            raise exception 'PUBLIC_SCHEMA_USAGE_REQUIRED';
        end if;
    end if;
end
$$;

-- 01-04. Identitas, parameter dan referensi internal.
create table public.workshops (
    id uuid primary key default gen_random_uuid(),
    name text not null check (btrim(name) <> ''),
    city text,
    end_allowance_cm numeric not null check (end_allowance_cm >= 0 and end_allowance_cm < 'Infinity'),
    buffer_pct numeric not null check (buffer_pct >= 0 and buffer_pct < 'Infinity'),
    max_layers integer not null check (max_layers > 0),
    max_marker_len_m numeric not null check (max_marker_len_m > 0 and max_marker_len_m < 'Infinity'),
    spacing_mm numeric not null default 2 check (spacing_mm between 0 and 50),
    edge_margin_mm numeric not null default 10 check (edge_margin_mm between 0 and 100),
    time_limit_s integer not null default 60 check (time_limit_s between 1 and 300),
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create table public.profiles (
    id uuid primary key references auth.users(id) on delete restrict,
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    display_name text not null check (btrim(display_name) <> ''),
    role text not null check (role in ('owner','cutter')),
    active boolean not null default true,
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id)
);

create table public.pattern_templates (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    style text not null check (style in ('kaos','kemeja','rok')),
    revision text not null check (btrim(revision) <> ''),
    label text not null check (btrim(label) <> ''),
    sizes jsonb not null check (
        jsonb_typeof(sizes) = 'array' and sizes <> '[]'::jsonb
        and sizes <@ '["S","M","L","XL","XXL"]'::jsonb
    ),
    source_ref text not null check (btrim(source_ref) <> ''),
    consumption_m_per_piece numeric check (
        consumption_m_per_piece > 0 and consumption_m_per_piece < 'Infinity'
    ),
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (workshop_id, style, revision)
);

create table public.suppliers (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    name text not null check (btrim(name) <> ''),
    fabric_type text not null check (btrim(fabric_type) <> ''),
    width_cm numeric not null check (width_cm between 50 and 320),
    price_per_m bigint not null check (price_per_m > 0),
    is_regular boolean not null default false,
    active boolean not null default true,
    destination_ref text not null check (btrim(destination_ref) <> ''),
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id)
);
create index suppliers_lookup on public.suppliers
    (workshop_id, lower(btrim(fabric_type)), width_cm, price_per_m) where active;
create unique index suppliers_regular on public.suppliers
    (workshop_id, lower(btrim(fabric_type)), width_cm) where active and is_regular;

-- 05-06. Version mewakili isi pesanan, terpisah dari perubahan status proses.
-- input_xid menyatukan satu PATCH dan seluruh perubahan ukuran dalam satu versi.
create table public.orders (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    created_by uuid not null,
    template_ref_id uuid,
    customer_label text,
    fabric_type text check (btrim(fabric_type) <> ''),
    fabric_width_cm numeric check (fabric_width_cm between 50 and 320),
    needed_by date,
    stated_total integer check (stated_total >= 0),
    warnings jsonb not null default '[]' check (jsonb_typeof(warnings) = 'array'),
    source_path text check (btrim(source_path) <> ''),
    goal text,
    status text not null default 'draft' check (status in (
        'draft','ready','planning','ready_for_review','locked','purchasing','purchased','completed'
    )),
    confirmed_total_version integer,
    completed_at timestamptz,
    version integer not null default 1 check (version > 0),
    input_xid xid8 not null default pg_current_xact_id(),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    foreign key (workshop_id, created_by) references public.profiles(workshop_id, id),
    foreign key (workshop_id, template_ref_id) references public.pattern_templates(workshop_id, id),
    check (status = 'draft' or (template_ref_id is not null and fabric_type is not null
        and fabric_width_cm is not null and needed_by is not null)),
    check (confirmed_total_version = version),
    check ((status = 'completed') = (completed_at is not null))
);
create index orders_by_status on public.orders (workshop_id, status, created_at desc, id desc);
create index orders_recent on public.orders (workshop_id, created_at desc, id desc);
create index orders_creator on public.orders (workshop_id, created_by);
create index orders_template on public.orders (workshop_id, template_ref_id) where template_ref_id is not null;

create table public.order_items (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    order_id uuid not null,
    size text not null check (size in ('S','M','L','XL','XXL')),
    qty integer not null check (qty between 1 and 5000),
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (order_id, size),
    foreign key (workshop_id, order_id) references public.orders(workshop_id, id)
);

-- 07. Satu order dapat direncanakan ulang. Run lama dipertahankan.
create table public.agent_runs (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    order_id uuid,
    requested_by uuid not null,
    parent_run_id uuid,
    order_version integer check (order_version > 0),
    supplier_id uuid,
    kind text not null check (kind in ('parse','production','purchase','offcut')),
    orchestrator text not null check (orchestrator in ('deterministic','llm')),
    goal text not null check (btrim(goal) <> ''),
    model text,
    status text not null default 'queued' check (status in (
        'queued','running','waiting_nesting','waiting_input','waiting_approval',
        'succeeded','failed','cancelled','superseded'
    )),
    input_snapshot jsonb not null check (jsonb_typeof(input_snapshot) = 'object'),
    current_step text,
    question jsonb check (jsonb_typeof(question) = 'object'),
    error_code text,
    tokens_in integer check (tokens_in >= 0),
    tokens_out integer check (tokens_out >= 0),
    started_at timestamptz,
    finished_at timestamptz,
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (workshop_id, order_id, id),
    unique (workshop_id, order_id, id, order_version, supplier_id),
    foreign key (workshop_id, supplier_id) references public.suppliers(workshop_id, id),
    check (kind <> 'production' or (order_version is not null and supplier_id is not null)),
    foreign key (workshop_id, order_id) references public.orders(workshop_id, id),
    foreign key (workshop_id, requested_by) references public.profiles(workshop_id, id),
    foreign key (workshop_id, order_id, parent_run_id)
        references public.agent_runs(workshop_id, order_id, id),
    check (order_id is not null or kind = 'parse'),
    check (parent_run_id is null or (order_id is not null and parent_run_id <> id)),
    check (finished_at >= started_at),
    check ((status in ('succeeded','failed','cancelled','superseded')) = (finished_at is not null))
);
create index runs_supplier on public.agent_runs (workshop_id, supplier_id);
create index runs_recent on public.agent_runs (order_id, created_at desc);
create index runs_requester on public.agent_runs (workshop_id, requested_by);
create index runs_parent on public.agent_runs (parent_run_id) where parent_run_id is not null;
create index runs_pending on public.agent_runs (workshop_id, created_at) where status = 'queued';
create unique index runs_one_active_production on public.agent_runs (order_id)
    where kind = 'production' and status in (
        'queued','running','waiting_nesting','waiting_input','waiting_approval'
    );

-- 08-09. Opsi A/B/C dan hamparan. Kode tampilan hanya unik di dalam run.
create table public.plan_options (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    order_id uuid not null,
    run_id uuid not null,
    order_version integer not null check (order_version > 0),
    code text not null check (code in ('A','B','C')),
    title text not null check (btrim(title) <> ''),
    status text not null default 'pending' check (status in (
        'pending','nesting','ready','locked','rejected','failed','superseded'
    )),
    supplier_id uuid not null,
    inputs jsonb not null check (jsonb_typeof(inputs) = 'object'),
    cost jsonb check (
        jsonb_typeof(cost) = 'object' and cost ?& array['fabric_m','cost_rp']
        and jsonb_typeof(cost->'fabric_m') = 'string'
        and cost->>'fabric_m' ~ '^[0-9]+[.][0-9]{2}$'
        and cost->>'fabric_m' !~ '^0+[.]00$'
        and jsonb_typeof(cost->'cost_rp') = 'number'
        and cost->>'cost_rp' ~ '^[0-9]+$'
    ),
    efficiency_pct numeric check (efficiency_pct between 0 and 100),
    payload_hash text check (payload_hash ~ '^[0-9a-f]{64}$'),
    locked_at timestamptz,
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (run_id, code),
    foreign key (workshop_id, order_id) references public.orders(workshop_id, id),
    foreign key (workshop_id, order_id, run_id, order_version, supplier_id)
        references public.agent_runs(workshop_id, order_id, id, order_version, supplier_id),
    foreign key (workshop_id, supplier_id) references public.suppliers(workshop_id, id),
    check (status not in ('ready','locked') or (cost is not null and efficiency_pct is not null)),
    check ((status = 'locked') = (locked_at is not null)),
    check (locked_at is null or payload_hash is not null)
);
create unique index options_one_locked on public.plan_options (order_id) where status = 'locked';
create index options_by_order on public.plan_options (workshop_id, order_id, order_version);
create index options_supplier on public.plan_options (workshop_id, supplier_id) where supplier_id is not null;

create function mp_private.valid_ratio(val jsonb) returns boolean
language sql immutable strict set search_path = pg_catalog as $$
    select case when jsonb_typeof(val) <> 'object' or val = '{}'::jsonb then false
        else not exists (
            select from jsonb_each(val) e
            where e.key not in ('S','M','L','XL','XXL')
                or jsonb_typeof(e.value) <> 'number'
                or e.value::text !~ '^[1-9][0-9]{0,3}$'
                or e.value > '5000'::jsonb
        ) end
$$;

create table public.lays (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    option_id uuid not null,
    position integer not null check (position >= 1),
    ratio jsonb not null check (mp_private.valid_ratio(ratio)),
    layers integer not null check (layers between 1 and 5000),
    est_marker_length_m numeric not null check (est_marker_length_m > 0 and est_marker_length_m < 'Infinity'),
    created_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (option_id, position),
    foreign key (workshop_id, option_id) references public.plan_options(workshop_id, id)
);

-- 10-11. Retry Celery memakai job yang sama. Pengajuan manual berikutnya menaikkan attempt_no.
create table public.nesting_jobs (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    lay_id uuid not null,
    task_id text generated always as (id::text) stored unique,
    attempt_no integer not null default 1 check (attempt_no > 0),
    retry_count integer not null default 0 check (retry_count between 0 and 2),
    status text not null default 'queued' check (status in ('queued','running','done','failed','cancelled')),
    params jsonb not null check (jsonb_typeof(params) = 'object'),
    progress integer not null default 0 check (progress between 0 and 100),
    queued_at timestamptz not null default now(),
    started_at timestamptz,
    finished_at timestamptz,
    error_code text,
    error_detail text,
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (workshop_id, lay_id, id),
    unique (lay_id, attempt_no),
    foreign key (workshop_id, lay_id) references public.lays(workshop_id, id),
    check (finished_at >= started_at),
    check ((status = 'done') = (progress = 100)),
    check (status not in ('queued','running') or progress <= 95),
    check ((status in ('done','failed','cancelled')) = (finished_at is not null))
);
create unique index jobs_one_live_or_done on public.nesting_jobs (lay_id) where status in ('queued','running','done');
create index jobs_queue on public.nesting_jobs (workshop_id, status, queued_at);
create index jobs_by_lay on public.nesting_jobs (lay_id, status);

-- Validasi struktur keluaran Sparrow. Pemeriksaan spasial tetap dilakukan worker.
create function mp_private.valid_placements(val jsonb) returns boolean
language plpgsql immutable strict set search_path = pg_catalog as $$
declare piece jsonb; pt jsonb;
begin
    if jsonb_typeof(val) <> 'array' or val = '[]'::jsonb then return false; end if;
    for piece in select value from jsonb_array_elements(val) loop
        if jsonb_typeof(piece->'piece_id') is distinct from 'string'
            or btrim(piece->>'piece_id') = ''
            or (piece->'rotation' in ('0'::jsonb,'180'::jsonb)) is not true
            or jsonb_typeof(piece->'points') is distinct from 'array' then
            return false;
        end if;
        if jsonb_array_length(piece->'points') < 3 then return false; end if;
        for pt in select value from jsonb_array_elements(piece->'points') loop
            if jsonb_typeof(pt) <> 'array' then return false; end if;
            if jsonb_array_length(pt) <> 2 or jsonb_typeof(pt->0) <> 'number'
                or jsonb_typeof(pt->1) <> 'number' then return false; end if;
        end loop;
    end loop;
    return true;
end
$$;

create table public.markers (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    lay_id uuid not null unique,
    job_id uuid not null unique,
    length_mm numeric not null check (length_mm > 0 and length_mm < 'Infinity'),
    fabric_width_mm numeric not null check (fabric_width_mm between 500 and 3200),
    efficiency_pct numeric not null check (efficiency_pct between 0 and 100),
    placements jsonb not null check (mp_private.valid_placements(placements)),
    payload_hash text not null check (payload_hash ~ '^[0-9a-f]{64}$'),
    locked_at timestamptz,
    created_at timestamptz not null default now(),
    unique (workshop_id, id),
    foreign key (workshop_id, lay_id) references public.lays(workshop_id, id),
    foreign key (workshop_id, lay_id, job_id) references public.nesting_jobs(workshop_id, lay_id, id)
);

-- 12. Event hanya dapat ditambah oleh layanan. seq dialokasikan oleh trigger.
create table public.run_events (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    run_id uuid not null,
    seq bigint not null check (seq > 0),
    event_type text not null check (btrim(event_type) <> ''),
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    created_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (run_id, seq),
    foreign key (workshop_id, run_id) references public.agent_runs(workshop_id, id)
);

-- 13. Hanya nesting di Fase 1. Tambahkan approval_id serta FK saat approvals tersedia.
create table public.delivery_outbox (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    kind text not null default 'nesting' check (kind = 'nesting'),
    job_id uuid not null,
    dedupe_key text not null check (btrim(dedupe_key) <> ''),
    status text not null default 'pending' check (status in ('pending','sending','sent','failed','cancelled')),
    attempts integer not null default 0 check (attempts >= 0),
    next_attempt_at timestamptz not null default now(),
    lease_until timestamptz,
    lease_token uuid,
    lease_owner name,
    last_error text,
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (workshop_id, dedupe_key),
    unique (job_id),
    foreign key (workshop_id, job_id) references public.nesting_jobs(workshop_id, id),
    check ((status = 'sending') = (lease_until is not null)),
    check ((status = 'sending') = (lease_token is not null)),
    check ((status = 'sending') = (lease_owner is not null))
);
create index outbox_due on public.delivery_outbox (workshop_id, status, next_attempt_at)
    where status in ('pending','failed');
create index outbox_expired on public.delivery_outbox (workshop_id, lease_until) where status = 'sending';

-- 14. API menyimpan referensi hasil, bukan isi respons sensitif.
create table public.request_keys (
    id uuid primary key default gen_random_uuid(),
    workshop_id uuid not null references public.workshops(id) on delete restrict,
    actor_id uuid not null,
    operation text not null check (btrim(operation) <> ''),
    key text not null check (btrim(key) <> ''),
    request_hash text not null check (request_hash ~ '^[0-9a-f]{64}$'),
    response_status integer check (response_status between 100 and 599),
    result_ref text,
    expires_at timestamptz not null default (now() + interval '24 hours'),
    version integer not null default 1 check (version > 0),
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (workshop_id, id),
    unique (workshop_id, actor_id, operation, key),
    foreign key (workshop_id, actor_id) references public.profiles(workshop_id, id),
    check (expires_at > created_at)
);
create index request_keys_expiry on public.request_keys (workshop_id, expires_at);


-- Kredensial login dipisahkan. Jangan jadikan role migrasi sebagai login layanan.
-- Parameter konteks adalah batas kepercayaan backend, bukan pemeriksaan tanda tangan JWT.
-- API memanggil fungsi ini hanya dengan sub hasil verifikasi. Jobs memakai id dari antrean.
create function mp_private.bind_context(subject uuid) returns void
language plpgsql set search_path = pg_catalog as $$
declare
    xid text := pg_current_xact_id()::text;
begin
    if current_user not in ('mp_api','mp_jobs') or subject is null
       or exists (select from pg_roles where rolname = session_user
                  and (rolsuper or rolbypassrls or rolcreaterole or rolcreatedb))
       or pg_has_role(session_user, 'mp_onboard', 'MEMBER')
       or pg_has_role(session_user, 'mp_api', 'MEMBER') = pg_has_role(session_user, 'mp_jobs', 'MEMBER')
       or exists (select from pg_roles where (rolsuper or rolbypassrls)
                  and pg_has_role(session_user, oid, 'MEMBER')) then
        raise exception 'INVALID_RUNTIME_LOGIN' using errcode = '42501';
    end if;
    if current_setting('mp.xid', true) = xid then
        raise exception 'CONTEXT_ALREADY_BOUND' using errcode = '42501';
    end if;
    perform set_config('mp.xid', xid, true);
    perform set_config('mp.subject', subject::text, true);
    if current_user = 'mp_jobs' then
        perform mp_private.lock_bound_run();
    end if;
end
$$;

create function mp_private.subject() returns uuid
language sql stable set search_path = pg_catalog as $$
    select case when current_setting('mp.xid',true) = pg_current_xact_id_if_assigned()::text
        then nullif(current_setting('mp.subject',true),'')::uuid end
$$;

create function mp_private.owner_workshop() returns uuid
language sql stable set search_path = pg_catalog as $$
    select workshop_id from public.profiles
    where id = mp_private.subject() and active and role = 'owner'
$$;

-- Pemulihan setelah restart hanya mengembalikan ID run untuk koordinator.
create function mp_private.pending_runs() returns table(run_id uuid)
language sql stable security definer set search_path = pg_catalog as $$
    select id from public.agent_runs
    where kind = 'production' and status in ('queued','running','waiting_nesting')
    order by created_at, id
$$;

-- Workshop diambil dari run internal, tidak menerima workshop_id dari antrean.
create function mp_private.job_workshop() returns uuid
language sql stable security definer set search_path = pg_catalog as $$
    select workshop_id from public.agent_runs
    where id = mp_private.subject() and kind = 'production'
$$;

-- Pendaftaran eksplisit oleh operator. UID harus sudah tersedia di Supabase Auth.
-- Satu UID tidak bisa membuat dua profil. Seluruh operasi dibatalkan jika FK gagal.
create function mp_private.onboard_owner(
    uid uuid, workshop_name text, owner_name text, allowance_cm numeric,
    buffer numeric, layers integer, table_m numeric, pattern_revision text,
    vendor text, material text, width_cm numeric, price bigint, destination text
) returns uuid
language plpgsql security definer set search_path = pg_catalog as $$
declare w uuid;
begin
    insert into public.workshops(name,end_allowance_cm,buffer_pct,max_layers,max_marker_len_m)
        values (workshop_name,allowance_cm,buffer,layers,table_m) returning id into w;
    insert into public.profiles(id,workshop_id,display_name,role)
        values (uid,w,owner_name,'owner');
    insert into public.pattern_templates(workshop_id,style,revision,label,sizes,source_ref)
        select w, s, pattern_revision, initcap(s), '["S","M","L","XL","XXL"]'::jsonb,
               'api/app/patterns/' || s
        from unnest(array['kaos','kemeja','rok']) s;
    insert into public.suppliers(workshop_id,name,fabric_type,width_cm,price_per_m,is_regular,destination_ref)
        values (w,vendor,material,width_cm,price,true,destination);
    return w;
end
$$;

-- P1-08. Titik masuk semua transaksi koordinator. Kunci induk sebelum anak.
-- Tidak ada I/O jaringan di dalam transaksi. Pekerjaan pesanan lain tetap paralel.
-- Pencarian awal tidak mengunci run. Sesudah menunggu order, baca ulang status run.
create function mp_private.lock_bound_run() returns void
language plpgsql security definer set search_path = pg_catalog as $$
declare
    rid uuid := mp_private.subject();
    oid_order uuid;
    ws uuid;
begin
    select order_id, workshop_id into oid_order, ws from public.agent_runs
        where id = rid and kind = 'production'
          and status in ('queued','running','waiting_nesting');
    if not found then return; end if;
    perform 1 from public.orders where id = oid_order and workshop_id = ws for update;
    perform 1 from public.agent_runs where id = rid and workshop_id = ws
        and order_id = oid_order and status in ('queued','running','waiting_nesting') for update;
end
$$;

-- Pengguna dapat membatalkan hanya produksi aktif di workshop miliknya.
-- Hasil false berlaku untuk run absen, di luar workshop, dan sudah terminal.
create function mp_private.cancel_run(rid uuid) returns boolean
language plpgsql security definer set search_path = pg_catalog as $$
declare
    ws uuid := mp_private.owner_workshop();
    oid_order uuid;
begin
    select order_id into oid_order from public.agent_runs
        where id = rid and workshop_id = ws and kind = 'production';
    if not found then return false; end if;
    perform 1 from public.orders where id = oid_order and workshop_id = ws for update;
    update public.agent_runs set status = 'cancelled'
        where id = rid and workshop_id = ws and order_id = oid_order
          and status in ('queued','running','waiting_nesting');
    return found;
end
$$;

-- Versi, konsistensi dan urutan peristiwa. Fungsi biasa mengikuti RLS pemanggil.
create function mp_private.touch_row() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    new.version := old.version + 1;
    new.updated_at := clock_timestamp();
    return new;
end
$$;

do $$
declare t text;
begin
    foreach t in array array['workshops','profiles','pattern_templates','suppliers','order_items',
        'agent_runs','plan_options','nesting_jobs','delivery_outbox','request_keys']
    loop
        execute format('create trigger touch_row before update on public.%I
            for each row execute function mp_private.touch_row()', t);
    end loop;
end
$$;

create function mp_private.version_order() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    new.updated_at := clock_timestamp();
    new.version := old.version;
    if old.status in ('locked','purchasing','purchased','completed') then
        raise exception 'ORDER_LOCKED' using errcode = '23514';
    end if;
    if new.input_xid <> old.input_xid or
        row(new.template_ref_id, new.customer_label, new.fabric_type, new.fabric_width_cm,
            new.needed_by, new.stated_total, new.goal, new.source_path)
        is distinct from
        row(old.template_ref_id, old.customer_label, old.fabric_type, old.fabric_width_cm,
            old.needed_by, old.stated_total, old.goal, old.source_path) then
        if new.status not in ('draft','ready') or old.status in ('locked','purchasing','purchased','completed') then
            raise exception 'ORDER_NOT_EDITABLE' using errcode = '23514';
        end if;
        new.input_xid := pg_current_xact_id();
        if old.input_xid <> new.input_xid then
            new.version := old.version + 1;
        end if;
        new.confirmed_total_version := null;
    end if;
    if new.status = 'ready_for_review' and not exists (
        select from public.plan_options p join public.agent_runs r
            on (r.workshop_id, r.id) = (p.workshop_id, p.run_id)
        where p.workshop_id = new.workshop_id and p.order_id = new.id
            and p.order_version = new.version and p.status = 'ready'
            and r.status not in ('cancelled','failed','superseded')
    ) then
        raise exception 'NO_READY_OPTION' using errcode = '23514';
    end if;
    return new;
end
$$;
create trigger version_order before update on public.orders
    for each row execute function mp_private.version_order();

-- API mengunci induk, mengubah item, lalu mengonfirmasi total pada versi akhir.
-- UPDATE induk juga mengantrekan pemeriksaan kuantitas di akhir transaksi.
create function mp_private.touch_order_from_item() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare parent uuid; ws uuid;
begin
    if tg_op = 'DELETE' then
        parent := old.order_id;
        ws := old.workshop_id;
    else
        parent := new.order_id;
        ws := new.workshop_id;
    end if;
    update public.orders set input_xid = pg_current_xact_id(), confirmed_total_version = null
        where workshop_id = ws and id = parent and status in ('draft','ready');
    if not found then
        raise exception 'ORDER_NOT_EDITABLE' using errcode = '23514';
    end if;
    return null;
end
$$;
create trigger touch_order_from_item after insert or update or delete on public.order_items
    for each row execute function mp_private.touch_order_from_item();

create function mp_private.check_order_total() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare o record; total bigint;
begin
    select id,workshop_id,status,version,stated_total,confirmed_total_version
        into strict o from public.orders where id = new.id and workshop_id = new.workshop_id;
    select coalesce(sum(qty), 0) into total from public.order_items
        where workshop_id = o.workshop_id and order_id = o.id;
    if total > 5000 or (o.status <> 'draft' and total = 0) then
        raise exception 'INVALID_ORDER_TOTAL' using errcode = '23514';
    end if;
    if o.status <> 'draft' and o.stated_total <> total
        and o.confirmed_total_version is distinct from o.version then
        raise exception 'TOTAL_CONFIRM_REQUIRED' using errcode = '23514';
    end if;
    return null;
end
$$;
create constraint trigger check_order_total after insert or update on public.orders
    deferrable initially deferred for each row execute function mp_private.check_order_total();

create function mp_private.number_event() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare
    parent_id uuid;
begin
    -- Cek visibilitas run dengan RLS pemanggil, termasuk run terminal.
    select order_id into parent_id from public.agent_runs
        where workshop_id = new.workshop_id and id = new.run_id;
    if not found then
        raise exception 'RUN_NOT_FOUND' using errcode = '23503';
    end if;

    -- P1-10. Koordinator memegang order lalu run aktif sejak bind_context.
    -- API harus menunggu pada order SEBELUM mengambil kunci nomor event.
    -- Jika urutannya terbalik, FK event menunggu KEY SHARE pada run sementara
    -- koordinator menunggu nomor event. API tidak perlu hak UPDATE pada run.
    if current_user = 'mp_api' and parent_id is not null then
        perform 1 from public.orders
            where workshop_id = new.workshop_id and id = parent_id for update;
        if not found then
            raise exception 'RUN_NOT_FOUND' using errcode = '23503';
        end if;
    end if;
    perform pg_advisory_xact_lock(hashtextextended(new.run_id::text, 1));
    select coalesce(max(seq), 0) + 1 into new.seq from public.run_events
        where workshop_id = new.workshop_id and run_id = new.run_id;
    return new;
end
$$;
create trigger number_event before insert on public.run_events
    for each row execute function mp_private.number_event();


-- P0. Setiap run membekukan pesanan, referensi harga dan batas produksi di server.
-- Parameter historis tidak dibaca ulang dari pengaturan yang bisa berubah.
create function mp_private.prepare_run() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare
    o public.orders%rowtype;
    w public.workshops%rowtype;
    p public.pattern_templates%rowtype;
    quantities jsonb;
    total integer;
    price bigint;
begin
    if new.kind <> 'production' or new.status <> 'queued' then
        raise exception 'PRODUCTION_ONLY' using errcode = '23514';
    end if;
    select * into o from public.orders
        where workshop_id = new.workshop_id and id = new.order_id for update;
    if not found or o.status not in ('ready','ready_for_review') then
        raise exception 'ORDER_NOT_READY' using errcode = '23514';
    end if;
    if new.order_version is distinct from o.version then
        raise exception 'VERSION_CONFLICT' using errcode = '23514';
    end if;
    if not isfinite(o.needed_by) or o.needed_by < (now() at time zone 'Asia/Jakarta')::date then
        raise exception 'INVALID_DEADLINE' using errcode = '23514';
    end if;
    select * into strict w from public.workshops where id = o.workshop_id;
    select * into strict p from public.pattern_templates
        where workshop_id = o.workshop_id and id = o.template_ref_id;
    select jsonb_object_agg(size,qty), coalesce(sum(qty),0) into quantities,total
        from public.order_items where workshop_id = o.workshop_id and order_id = o.id;
    if total not between 1 and 5000 or not (p.sizes ?& array(select jsonb_object_keys(quantities))) then
        raise exception 'INVALID_ORDER_ITEMS' using errcode = '23514';
    end if;
    if o.stated_total <> total and o.confirmed_total_version is distinct from o.version then
        raise exception 'TOTAL_CONFIRM_REQUIRED' using errcode = '23514';
    end if;
    -- Pilihan eksplisit harus cocok. Default adalah langganan, lalu harga terendah.
    select s.id,s.price_per_m into new.supplier_id,price
    from public.suppliers s
    where s.workshop_id = o.workshop_id and s.active and s.width_cm = o.fabric_width_cm
      and lower(btrim(s.fabric_type)) = lower(btrim(o.fabric_type))
      and (new.supplier_id is null or s.id = new.supplier_id)
    order by s.is_regular desc, s.price_per_m, s.id limit 1;
    if not found then raise exception 'PRICE_REQUIRED' using errcode = '23514'; end if;
    new.input_snapshot := jsonb_build_object(
        'order_id',o.id, 'order_version',o.version, 'goal',new.goal,
        'size_qty',quantities, 'total_qty',total, 'needed_by',o.needed_by,
        'template_id',p.style, 'revision',p.revision, 'source_ref',p.source_ref,
        'consumption_m_per_piece',p.consumption_m_per_piece,
        'fabric_type',o.fabric_type, 'fabric_width_cm',o.fabric_width_cm,
        'supplier_id',new.supplier_id, 'price_per_m',price,
        'end_allowance_cm',w.end_allowance_cm, 'buffer_pct',w.buffer_pct,
        'max_layers',w.max_layers, 'max_marker_len_m',w.max_marker_len_m,
        'spacing_mm',w.spacing_mm, 'edge_margin_mm',w.edge_margin_mm,
        'time_limit_s',w.time_limit_s, 'seam_allowance_cm',1
    );
    return new;
end
$$;
create trigger prepare_run before insert on public.agent_runs
    for each row execute function mp_private.prepare_run();

create function mp_private.guard_run() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    if new.status = old.status and old.status in ('queued','running','waiting_nesting') then
        return new;
    end if;
    if not (
        (old.status = 'queued' and new.status = 'running')
        or (old.status = 'running' and new.status in ('waiting_nesting','succeeded'))
        or (old.status = 'waiting_nesting' and new.status = 'running')
        or (old.status in ('queued','running','waiting_nesting') and new.status in ('failed','cancelled','superseded'))
        or (old.status = 'succeeded' and new.status = 'superseded')
    ) then raise exception 'INVALID_RUN_TRANSITION' using errcode = '23514'; end if;
    if new.status = 'succeeded' and (
        not exists (select from public.plan_options where run_id = new.id and status = 'ready')
        or exists (select from public.plan_options where run_id = new.id and status in ('pending','nesting'))
    ) then raise exception 'RUN_INCOMPLETE' using errcode = '23514'; end if;
    if new.status = 'running' then new.started_at := coalesce(old.started_at,clock_timestamp()); end if;
    if new.status in ('succeeded','failed','cancelled','superseded') then
        new.finished_at := coalesce(old.finished_at,clock_timestamp());
    end if;
    return new;
end
$$;
create trigger guard_run before update on public.agent_runs
    for each row execute function mp_private.guard_run();

-- Trigger internal mengubah status lintas layanan dengan identitas baris dari FK.
-- Riwayat marker dan peristiwa dipertahankan. Tidak dapat dipanggil sebagai RPC.
create function mp_private.sync_run() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
begin
    if tg_op = 'INSERT' then
        update public.agent_runs set status = 'superseded'
        where workshop_id = new.workshop_id and order_id = new.order_id
          and kind = 'production' and status = 'succeeded' and id <> new.id;
        update public.orders set status = 'planning'
        where workshop_id = new.workshop_id and id = new.order_id and version = new.order_version;
    elsif new.status = 'succeeded' then
        update public.orders set status = 'ready_for_review'
        where workshop_id = new.workshop_id and id = new.order_id
          and version = new.order_version and status = 'planning';
        if not found then raise exception 'STALE_RUN' using errcode = '23514'; end if;
    elsif new.status in ('failed','cancelled','superseded') then
        update public.plan_options set status = 'superseded'
            where workshop_id = new.workshop_id and run_id = new.id and status in ('pending','nesting','ready');
        if new.status <> 'superseded' then
            update public.orders set status = 'ready' where workshop_id = new.workshop_id
                and id = new.order_id and version = new.order_version and status = 'planning';
        end if;
    end if;
    return null;
end
$$;
create trigger sync_run after insert or update of status on public.agent_runs
    for each row execute function mp_private.sync_run();

create function mp_private.invalidate_order() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
begin
    update public.agent_runs set status = 'superseded'
        where workshop_id = new.workshop_id and order_id = new.id and kind = 'production'
        and status in ('queued','running','waiting_nesting','succeeded');
    return null;
end
$$;
create trigger invalidate_order after update on public.orders for each row
    when (new.status in ('draft','ready') and
          (old.version <> new.version or old.status in ('planning','ready_for_review')))
    execute function mp_private.invalidate_order();


-- Satu upaya aktif atau sukses per lay. task_id ditetapkan sebelum pengiriman Celery.
create function mp_private.prepare_job() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare snapshot jsonb; previous integer;
begin
    select p.inputs into snapshot from public.lays l join public.plan_options p on p.id = l.option_id
    where l.id = new.lay_id and l.workshop_id = new.workshop_id and p.status = 'nesting'
    for update of p;
    if not found then raise exception 'OPTION_NOT_NESTING' using errcode = '23514'; end if;
    select max(attempt_no) into previous from public.nesting_jobs
        where workshop_id = new.workshop_id and lay_id = new.lay_id;
    if new.attempt_no <> coalesce(previous,0)+1 then
        raise exception 'INVALID_ATTEMPT' using errcode = '23514';
    end if;
    if jsonb_typeof(new.params->'pieces') is distinct from 'array' or new.params->'pieces' = '[]'::jsonb then
        raise exception 'PIECES_REQUIRED' using errcode = '23514';
    end if;
    if exists (
        select from jsonb_array_elements(new.params->'pieces') x
        where jsonb_typeof(x->'piece_id') is distinct from 'string' or btrim(x->>'piece_id') = ''
           or jsonb_typeof(x->'quantity') is distinct from 'number' or x->>'quantity' !~ '^[1-9][0-9]*$'
           or jsonb_typeof(x->'points') is distinct from 'array'
    ) then raise exception 'INVALID_PIECES' using errcode = '23514'; end if;
    -- Nama field mengikuti NestingRequest. Batas berasal dari snapshot.
    new.params := jsonb_build_object(
        'job_id',new.id, 'pieces',new.params->'pieces',
        'fabric_width_mm',(snapshot->>'fabric_width_cm')::numeric * 10,
        'max_marker_length_mm',(snapshot->>'max_marker_len_m')::numeric * 1000,
        'spacing_mm',snapshot->'spacing_mm', 'edge_margin_mm',snapshot->'edge_margin_mm',
        'time_limit_s',snapshot->'time_limit_s', 'seed',42
    );
    return new;
end
$$;
create trigger prepare_job before insert on public.nesting_jobs
    for each row execute function mp_private.prepare_job();

create function mp_private.schedule_job() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
begin
    if tg_op = 'INSERT' then
        insert into public.delivery_outbox(workshop_id,job_id,dedupe_key)
            values (new.workshop_id,new.id,'nesting/' || new.task_id);
    elsif new.status in ('cancelled','failed','done') then
        update public.delivery_outbox
        set status = case when new.status = 'done' then 'sent' else 'cancelled' end,
            lease_until = null, lease_token = null, lease_owner = null
        where workshop_id = new.workshop_id and job_id = new.id and status in ('pending','sending','failed');
    end if;
    return null;
end
$$;
create trigger schedule_job after insert or update of status on public.nesting_jobs
    for each row execute function mp_private.schedule_job();

-- P1-09. Hanya dua fungsi berikut boleh memutasi antrean dari sisi koordinator.
-- Keduanya mengunci baris sebelum membaca jam. Token hanya dikembalikan saat klaim.
create function mp_private.lock_delivery(jid uuid) returns public.delivery_outbox
language plpgsql security definer set search_path = pg_catalog as $$
declare
    d public.delivery_outbox%rowtype;
begin
    select ob.* into d from public.delivery_outbox ob
        join public.nesting_jobs j on j.id = ob.job_id
        join public.lays l on l.id = j.lay_id
        join public.plan_options p on p.id = l.option_id
        join public.agent_runs r on r.id = p.run_id
    where ob.job_id = jid and r.id = mp_private.subject() and r.workshop_id = ob.workshop_id
        and r.kind = 'production' and r.status in ('running','waiting_nesting')
        and p.status = 'nesting' and j.status in ('queued','running')
    for update of ob;
    if not found then raise exception 'DELIVERY_UNAVAILABLE' using errcode = '23514'; end if;
    return d;
end
$$;

create function mp_private.claim_delivery(jid uuid, ttl_seconds integer default 60)
returns table (claim_token uuid, claim_version integer, expires_at timestamptz)
language plpgsql security definer set search_path = pg_catalog as $$
declare
    d public.delivery_outbox%rowtype;
    ts timestamptz;
begin
    if ttl_seconds is null or ttl_seconds not between 1 and 300 then
        raise exception 'INVALID_LEASE_TTL' using errcode = '23514';
    end if;
    d := mp_private.lock_delivery(jid);
    ts := clock_timestamp();
    if not ((d.status in ('pending','failed') and d.next_attempt_at <= ts)
         or (d.status = 'sending' and d.lease_until <= ts)) then
        raise exception 'DELIVERY_NOT_DUE' using errcode = '23514';
    end if;
    return query update public.delivery_outbox as ob
        set status = 'sending', lease_token = gen_random_uuid(), lease_owner = session_user,
            lease_until = ts + make_interval(secs => ttl_seconds), attempts = ob.attempts + 1
        where ob.id = d.id
        returning ob.lease_token, ob.version, ob.lease_until;
end
$$;

create function mp_private.finish_delivery(
    jid uuid, claim_token uuid, claim_version integer, sent boolean,
    error_code text default null, retry_seconds integer default 30
) returns void
language plpgsql security definer set search_path = pg_catalog as $$
declare
    d public.delivery_outbox%rowtype;
begin
    if sent is null or retry_seconds is null or retry_seconds not between 0 and 86400 then
        raise exception 'INVALID_DELIVERY_RESULT' using errcode = '23514';
    end if;
    d := mp_private.lock_delivery(jid);
    update public.delivery_outbox ob
       set status = case when sent then 'sent' else 'failed' end,
           lease_token = null, lease_until = null, lease_owner = null,
           last_error = case when not sent then left(error_code,128) end,
           next_attempt_at = case when sent then ob.next_attempt_at
                                  else clock_timestamp() + make_interval(secs => retry_seconds) end
     where ob.id = d.id and ob.status = 'sending' and ob.lease_owner = session_user
       and ob.lease_token = claim_token and ob.version = claim_version
       and ob.lease_until > clock_timestamp();
    if not found then raise exception 'STALE_DELIVERY_CLAIM' using errcode = '23514'; end if;
end
$$;

create function mp_private.guard_job() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    if old.status in ('done','failed','cancelled') then
        raise exception 'JOB_ALREADY_FINAL' using errcode = '23514';
    end if;
    if new.retry_count < old.retry_count or new.retry_count > old.retry_count + 1
       or (new.retry_count > old.retry_count and new.status <> 'queued')
       or (old.status = 'running' and new.status = 'queued' and new.retry_count = old.retry_count) then
        raise exception 'INVALID_RETRY' using errcode = '23514';
    end if;
    if new.status = 'running' then new.started_at := coalesce(old.started_at,clock_timestamp()); end if;
    if new.status in ('done','failed','cancelled') then new.finished_at := clock_timestamp(); end if;
    return new;
end
$$;
create trigger guard_job before update on public.nesting_jobs
    for each row execute function mp_private.guard_job();

create function mp_private.check_marker_job() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    if not exists (
        select from public.nesting_jobs j
        where j.workshop_id = new.workshop_id and j.lay_id = new.lay_id
            and j.id = new.job_id and j.status = 'done'
    ) then
        raise exception 'MARKER_JOB_NOT_DONE' using errcode = '23514';
    end if;
    if not exists (
        select from public.nesting_jobs j
        where j.id = new.job_id and new.length_mm <= (j.params->>'max_marker_length_mm')::numeric
          and new.fabric_width_mm = (j.params->>'fabric_width_mm')::numeric
    ) then raise exception 'MARKER_DIMENSIONS' using errcode = '23514'; end if;
    if exists (
        with expected as (
            select piece->>'piece_id' as id, sum((piece->>'quantity')::numeric) as qty
            from public.nesting_jobs j, lateral jsonb_array_elements(j.params->'pieces') piece
            where j.id = new.job_id group by 1
        ), actual as (
            select part->>'piece_id' as id, count(*) as qty
            from jsonb_array_elements(new.placements) part group by 1
        )
        select from expected full join actual using (id) where expected.qty is distinct from actual.qty
    ) then raise exception 'PLACEMENT_MISMATCH' using errcode = '23514'; end if;
    return new;
end
$$;
create trigger check_marker_job before insert on public.markers
    for each row execute function mp_private.check_marker_job();

create function mp_private.require_marker() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    if not exists (select from public.markers where workshop_id = new.workshop_id and job_id = new.id) then
        raise exception 'MISSING_MARKER' using errcode = '23514';
    end if;
    return null;
end
$$;
create constraint trigger require_marker after insert or update on public.nesting_jobs
    deferrable initially deferred for each row when (new.status = 'done')
    execute function mp_private.require_marker();

-- Lay hanya ditambah selama penyusunan. Aplikasi tidak dapat memperbarui atau menghapus lay.
create function mp_private.guard_lay() returns trigger
language plpgsql set search_path = pg_catalog as $$
begin
    perform 1 from public.plan_options
        where workshop_id = new.workshop_id and id = new.option_id and status = 'pending' for update;
    if not found then
        raise exception 'OPTION_NOT_PENDING' using errcode = '23514';
    end if;
    if exists (
        select from public.plan_options p where p.id = new.option_id
          and (new.layers > (p.inputs->>'max_layers')::integer
               or new.est_marker_length_m > (p.inputs->>'max_marker_len_m')::numeric)
    ) then raise exception 'LAY_LIMIT_EXCEEDED' using errcode = '23514'; end if;
    return new;
end
$$;
create trigger guard_lay before insert on public.lays
    for each row execute function mp_private.guard_lay();

-- Ambil snapshot server dari run yang sedang aktif. Referensi pemasok dan versi
-- juga dilindungi oleh satu FK gabungan terhadap run tersebut.
create function mp_private.validate_option() returns trigger
language plpgsql set search_path = pg_catalog as $$
declare
    meters numeric; baseline numeric; saved numeric; price numeric; weighted numeric;
    expected_cost jsonb;
begin
    if tg_op = 'INSERT' then
        if new.status <> 'pending' then raise exception 'OPTION_MUST_START_PENDING' using errcode = '23514'; end if;
        select r.input_snapshot, r.supplier_id, r.order_version
            into new.inputs, new.supplier_id, new.order_version
        from public.agent_runs r where r.workshop_id = new.workshop_id and r.order_id = new.order_id
            and r.id = new.run_id and r.status = 'running' and r.kind = 'production' for update;
        if not found then raise exception 'RUN_NOT_RUNNING' using errcode = '23514'; end if;
        return new;
    end if;
    if not ((old.status = 'pending' and new.status in ('nesting','failed','superseded'))
        or (old.status = 'nesting' and new.status in ('ready','failed','superseded'))
        or (old.status = 'ready' and new.status = 'superseded')) then
        raise exception 'INVALID_OPTION_TRANSITION' using errcode = '23514';
    end if;
    -- P1-07. Hanya propagasi dari run terminal yang boleh menonaktifkan opsi.
    if new.status = 'superseded' and not exists (
        select from public.agent_runs r where r.id = old.run_id
          and r.order_id = old.order_id and r.workshop_id = old.workshop_id
          and r.status in ('failed','cancelled','superseded')
    ) then
        raise exception 'OPTION_REQUIRES_RUN_INVALIDATION' using errcode = '23514';
    end if;
    if new.status in ('failed','superseded') then
        new.cost := old.cost;
        new.efficiency_pct := old.efficiency_pct;
        new.payload_hash := old.payload_hash;
        return new;
    end if;
    if not exists (
        select from public.orders o join public.agent_runs r
            on (r.workshop_id, r.order_id) = (o.workshop_id, o.id)
        where o.workshop_id = new.workshop_id and o.id = new.order_id
            and o.version = new.order_version and r.id = new.run_id and r.kind = 'production'
            and r.status in ('running','waiting_nesting') and o.status = 'planning'
    ) then
        raise exception 'INVALID_PRODUCTION_RUN_OR_VERSION' using errcode = '23514';
    end if;
    if new.status not in ('nesting','ready','locked') then return new; end if;
    if not exists (select from public.lays where workshop_id = new.workshop_id and option_id = new.id)
        or exists (
        with actual as (
            select r.key as size, sum(r.value::integer * l.layers) as qty
            from public.lays l cross join lateral jsonb_each_text(l.ratio) r
            where l.workshop_id = new.workshop_id and l.option_id = new.id group by r.key
        ), expected as (
            select size, qty from public.order_items
            where workshop_id = new.workshop_id and order_id = new.order_id
        )
        select from actual full join expected using (size)
        where actual.qty is distinct from expected.qty
    ) then
        raise exception 'LAY_QUANTITY_MISMATCH' using errcode = '23514';
    end if;
    if new.status in ('ready','locked') and exists (
        select from public.lays l where l.workshop_id = new.workshop_id and l.option_id = new.id
        and not exists (select from public.markers m where m.workshop_id = l.workshop_id and m.lay_id = l.id)
    ) then
        raise exception 'OPTION_INCOMPLETE' using errcode = '23514';
    end if;
    if new.status = 'nesting' then
        if new.cost is not null or new.efficiency_pct is not null or new.payload_hash is not null then
            raise exception 'PREMATURE_RESULT' using errcode = '23514';
        end if;
        return new;
    end if;

    -- BR-04/05/06. Ke atas hanya sekali untuk kebutuhan. Rupiah dan baseline
    -- memakai round(numeric) seperti ROUND_HALF_UP pada calc_fabric_cost.py.
    select ceil(sum((m.length_mm / 1000 + (new.inputs->>'end_allowance_cm')::numeric / 100)
                    * l.layers) * (100 + (new.inputs->>'buffer_pct')::numeric)) / 100,
           round(sum(m.efficiency_pct * m.length_mm * l.layers) / sum(m.length_mm * l.layers), 2)
        into meters, weighted
        from public.lays l join public.markers m on m.lay_id = l.id
        where l.workshop_id = new.workshop_id and l.option_id = new.id;
    meters := round(meters,2);
    price := (new.inputs->>'price_per_m')::numeric;
    baseline := round((new.inputs->>'consumption_m_per_piece')::numeric
                     * (new.inputs->>'total_qty')::integer, 2);
    saved := round(baseline - meters, 2);
    expected_cost := jsonb_build_object(
        'fabric_m',meters::text, 'cost_rp',round(meters*price),
        'baseline_m',baseline::text, 'saved_m',saved::text,
        'saved_rp',round(saved*price), 'saved_pct',round(100 * saved / nullif(baseline,0),2)
    );
    if new.cost is not null and (not expected_cost @> new.cost
       or not (new.cost ?& array['fabric_m','cost_rp'])) then
        raise exception 'COST_MISMATCH' using errcode = '23514';
    end if;
    -- Worker membulatkan efisiensi per marker ke dua desimal.
    if new.efficiency_pct is not null and abs(new.efficiency_pct - weighted) > 0.01 then
        raise exception 'EFFICIENCY_MISMATCH' using errcode = '23514';
    end if;
    new.cost := expected_cost;
    new.efficiency_pct := weighted;
    return new;
end
$$;
create trigger validate_option before insert or update on public.plan_options
    for each row execute function mp_private.validate_option();

create function mp_private.stop_option_jobs() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
begin
    update public.nesting_jobs j set status = 'cancelled'
    from public.lays l where j.workshop_id = new.workshop_id and l.option_id = new.id
        and j.lay_id = l.id and j.status in ('queued','running');
    return null;
end
$$;
create trigger stop_option_jobs after update of status on public.plan_options
    for each row when (new.status in ('failed','superseded'))
    execute function mp_private.stop_option_jobs();

-- Invarian akhir transaksi. Koreksi dan replan boleh melalui status sementara.
create function mp_private.check_review_state() returns trigger
language plpgsql security definer set search_path = pg_catalog as $$
declare
    target uuid;
begin
    if tg_table_name = 'orders' then target := new.id;
    else target := new.order_id; end if;
    if exists (
        select from public.orders o
        where o.id = target and o.workshop_id = new.workshop_id and o.status = 'ready_for_review'
          and not exists (
              select from public.agent_runs r join public.plan_options p
                on p.run_id = r.id and p.workshop_id = r.workshop_id and p.order_id = r.order_id
              where r.order_id = o.id and r.workshop_id = o.workshop_id
                and r.kind = 'production' and r.status = 'succeeded' and r.order_version = o.version
                and p.status = 'ready' and p.order_version = o.version
          )
    ) then raise exception 'REVIEW_REQUIRES_READY_OPTION' using errcode = '23514'; end if;
    return null;
end
$$;
create constraint trigger check_review_order after insert or update of status, version on public.orders
    deferrable initially deferred for each row when (new.status = 'ready_for_review')
    execute function mp_private.check_review_state();
create constraint trigger check_review_run after update of status on public.agent_runs
    deferrable initially deferred for each row when (old.status = 'succeeded')
    execute function mp_private.check_review_state();
create constraint trigger check_review_option after update of status on public.plan_options
    deferrable initially deferred for each row when (old.status = 'ready')
    execute function mp_private.check_review_state();

-- Akses fungsi privat diberikan satu per satu. Trigger internal tidak dapat
-- dieksekusi sebagai RPC. Tidak ada DML untuk login onboarding.
revoke execute on all functions in schema mp_private from public, anon, authenticated, service_role;
grant execute on function mp_private.onboard_owner(uuid,text,text,numeric,numeric,integer,numeric,
    text,text,text,numeric,bigint,text) to mp_onboard;
grant execute on function mp_private.bind_context(uuid), mp_private.subject() to mp_api, mp_jobs;
grant execute on function mp_private.owner_workshop(), mp_private.cancel_run(uuid) to mp_api;
grant execute on function mp_private.lock_bound_run(), mp_private.claim_delivery(uuid,integer),
    mp_private.finish_delivery(uuid,uuid,integer,boolean,text,integer) to mp_jobs;
grant execute on function mp_private.pending_runs(), mp_private.job_workshop(),
    mp_private.valid_ratio(jsonb), mp_private.valid_placements(jsonb) to mp_jobs;

-- Hanya tabel baru. Jangan ubah default privileges atau kebijakan objek lama.
do $$
declare t text;
begin
    foreach t in array array[
        'workshops','profiles','pattern_templates','suppliers','orders','order_items','agent_runs',
        'plan_options','lays','nesting_jobs','markers','run_events','delivery_outbox','request_keys'
    ] loop
        execute format('revoke all on public.%I from public, anon, authenticated, service_role', t);
        execute format('alter table public.%I enable row level security', t);
        execute format('alter table public.%I force row level security', t);
    end loop;
end
$$;

-- Profil sendiri memutus rekursi saat owner_workshop() membaca profiles.
create policy own_profile on public.profiles for select to mp_api
    using (active and id = (select mp_private.subject()));
create policy owner_workshop on public.workshops to mp_api
    using (id = (select mp_private.owner_workshop()))
    with check (id = (select mp_private.owner_workshop()));
create policy own_request on public.request_keys to mp_api
    using (workshop_id = (select mp_private.owner_workshop()) and actor_id = (select mp_private.subject()))
    with check (workshop_id = (select mp_private.owner_workshop()) and actor_id = (select mp_private.subject()));

-- Hak riil adalah irisan GRANT kolom/operasi di bawah dengan kebijakan baris.
do $$
declare t text;
begin
    foreach t in array array[
        'pattern_templates','suppliers','orders','order_items','agent_runs',
        'plan_options','lays','nesting_jobs','markers','run_events'
    ] loop
        execute format('create policy api_tenant on public.%I to mp_api
            using (workshop_id = (select mp_private.owner_workshop()))
            with check (workshop_id = (select mp_private.owner_workshop()))', t);
    end loop;
    foreach t in array array[
        'orders','order_items','agent_runs','plan_options','lays',
        'nesting_jobs','markers','run_events','delivery_outbox'
    ] loop
        execute format('create policy jobs_tenant on public.%I to mp_jobs
            using (workshop_id = (select mp_private.job_workshop()))
            with check (workshop_id = (select mp_private.job_workshop()))', t);
    end loop;
end
$$;

-- Selain satu workshop, proses latar dibatasi ke satu run beserta turunannya.
create policy job_run on public.agent_runs as restrictive to mp_jobs
    using (id = (select mp_private.subject()));
create policy job_order on public.orders as restrictive to mp_jobs
    using (id in (select order_id from public.agent_runs));
create policy job_item on public.order_items as restrictive to mp_jobs
    using (order_id in (select order_id from public.agent_runs));
create policy job_option on public.plan_options as restrictive to mp_jobs
    using (run_id = (select mp_private.subject()));
create policy job_event on public.run_events as restrictive to mp_jobs
    using (run_id = (select mp_private.subject()));
create policy job_lay on public.lays as restrictive to mp_jobs
    using (option_id in (select id from public.plan_options));
create policy job_nesting on public.nesting_jobs as restrictive to mp_jobs
    using (lay_id in (select id from public.lays));
create policy job_marker on public.markers as restrictive to mp_jobs
    using (lay_id in (select id from public.lays));
create policy job_outbox on public.delivery_outbox as restrictive to mp_jobs
    using (job_id in (select id from public.nesting_jobs));

create policy order_actor on public.orders as restrictive for insert to mp_api
    with check (created_by = (select mp_private.subject()) and status in ('draft','ready'));
create policy run_actor on public.agent_runs as restrictive for insert to mp_api
    with check (requested_by = (select mp_private.subject()) and kind = 'production'
        and status = 'queued' and orchestrator = 'deterministic');
create policy order_phase_api on public.orders as restrictive for update to mp_api
    using (status in ('draft','ready','planning','ready_for_review'))
    with check (status in ('draft','ready'));
create policy job_run_transition on public.agent_runs as restrictive for update to mp_jobs
    using (status in ('queued','running','waiting_nesting'))
    with check (status in ('running','waiting_nesting','succeeded','failed'));
create policy option_phase on public.plan_options as restrictive to mp_jobs
    using (status <> 'locked')
    with check (status not in ('locked','superseded') and locked_at is null);
create policy marker_phase on public.markers as restrictive for insert to mp_jobs
    with check (locked_at is null);
create policy expired_requests on public.request_keys as restrictive for delete to mp_api
    using (expires_at <= now());

-- FastAPI. Buat workshop, profil dan data referensi melalui onboarding tepercaya
-- yang terpisah. API tidak dapat mengangkat role atau mengubah identitas baris.
grant select on public.profiles, public.workshops, public.pattern_templates, public.orders,
    public.order_items, public.agent_runs, public.plan_options, public.lays,
    public.nesting_jobs, public.markers, public.run_events, public.request_keys to mp_api;
grant select (id, workshop_id, name, fabric_type, width_cm, price_per_m, is_regular, active)
    on public.suppliers to mp_api;
grant update (name, city, end_allowance_cm, buffer_pct, max_layers, max_marker_len_m, time_limit_s)
    on public.workshops to mp_api;
grant update (consumption_m_per_piece) on public.pattern_templates to mp_api;
grant insert (id, workshop_id, created_by, template_ref_id, customer_label, fabric_type,
    fabric_width_cm, needed_by, stated_total, warnings, source_path, goal, status),
    update (template_ref_id, customer_label, fabric_type, fabric_width_cm, needed_by, stated_total,
    warnings, source_path, goal, status, confirmed_total_version, input_xid)
    on public.orders to mp_api;
grant insert (id, workshop_id, order_id, size, qty), update (qty), delete on public.order_items to mp_api;
grant insert (id, workshop_id, order_id, requested_by, parent_run_id, kind, orchestrator, goal, order_version, supplier_id)
    on public.agent_runs to mp_api;
grant insert (id, workshop_id, actor_id, operation, key, request_hash),
    update (response_status, result_ref), delete on public.request_keys to mp_api;
grant insert (id, workshop_id, run_id, event_type, payload) on public.run_events to mp_api, mp_jobs;

-- Koordinator backend bertindak atas satu run. Sparrow tidak memegang login SQL.
grant select (id, workshop_id, version, status, stated_total, confirmed_total_version)
    on public.orders to mp_jobs;
grant select (workshop_id, order_id, size, qty) on public.order_items to mp_jobs;
grant select on public.agent_runs, public.plan_options, public.lays, public.nesting_jobs,
    public.markers, public.run_events to mp_jobs;
grant update (status, current_step, error_code) on public.agent_runs to mp_jobs;
grant insert (id, workshop_id, order_id, run_id, code, title),
    update (status, cost, efficiency_pct, payload_hash) on public.plan_options to mp_jobs;
grant insert (id, workshop_id, option_id, position, ratio, layers, est_marker_length_m)
    on public.lays to mp_jobs;
grant insert (id, workshop_id, lay_id, attempt_no, params),
    update (retry_count, status, progress, error_code, error_detail) on public.nesting_jobs to mp_jobs;
grant insert (id, workshop_id, lay_id, job_id, length_mm, fabric_width_mm,
    efficiency_pct, placements, payload_hash) on public.markers to mp_jobs;
grant select (id, workshop_id, kind, job_id, dedupe_key, status, attempts, next_attempt_at,
    lease_until, last_error, version, created_at, updated_at) on public.delivery_outbox to mp_jobs;

commit;
