#!/bin/sh
# Dalam container uji. Dua koneksi sungguhan, pengamat memastikan sesi kedua
# benar-benar menunggu lock sesi pertama sebelum kita mengizinkan COMMIT.
set -eu
sql() { psql -XqAt -v ON_ERROR_STOP=1 "$@"; }
pair() {
    {
        cat "$1-a"
        echo '\! touch /tmp/held; for i in $(seq 1 250); do [ ! -e /tmp/release ] || break; sleep 0.04; done'
        if [ -f "$1-finish" ]; then cat "$1-finish"; fi
        echo 'commit;'
    } | PGAPPNAME=first sql > a.log 2>&1 &
    a=$!
    for i in $(seq 1 100); do
        if [ -e /tmp/held ]; then break; fi
        sleep 0.04
    done
    if [ ! -e /tmp/held ]; then cat a.log; exit 1; fi
    PGAPPNAME=second sql -f "$1-b" > b.log 2>&1 &
    b=$!
    blocked=0
    for i in $(seq 1 70); do
        blocked=$(sql -c "select count(*) from pg_stat_activity where application_name='second' and wait_event_type='Lock' and exists (select from pg_stat_activity first_session where first_session.application_name='first' and first_session.pid = any(pg_blocking_pids(pg_stat_activity.pid)))")
        if [ "$blocked" = 1 ]; then break; fi
        sleep 0.04
    done
    touch /tmp/release
    wait "$a" || { cat a.log; exit 1; }
    wait "$b" || { cat b.log; exit 1; }
    if [ "$blocked" != 1 ]; then cat a.log b.log; exit 1; fi
    rm -f /tmp/held /tmp/release
    echo "PASS: $1 (dua koneksi, lock teramati)"
}
cat > run-a <<'SQL'
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
values ('00000000-0000-0000-0000-000000000043','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','A',3);
SQL
cat > run-b <<'SQL'
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
select spec.reject($q$insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
values ('00000000-0000-0000-0000-000000000044','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','B',3)$q$,'ORDER_NOT_READY');
commit;
SQL
pair run
cat > events-a <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
insert into public.run_events(workshop_id,run_id,event_type,payload) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','job.progress','{}');
SQL
cp events-a events-b
echo 'commit;' >> events-b
pair events
sql <<'SQL'
do $$ begin
    assert (select count(*)=1 from public.agent_runs where status='queued');
    assert (select count(*)=2 and min(seq)=1 and max(seq)=2 from public.run_events where run_id='00000000-0000-0000-0000-000000000043');
end $$;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
update public.agent_runs set status='running';
insert into public.plan_options(id,workshop_id,order_id,run_id,code,title)
    values ('00000000-0000-0000-0000-000000000054','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000043','A','race');
insert into public.lays(id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
    values ('00000000-0000-0000-0000-000000000065','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000054',1,'{"M":3,"L":1}',1,3);
update public.plan_options set status='nesting';
commit;
SQL
cat > jobs-a <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
insert into public.nesting_jobs(id,workshop_id,lay_id,params)
    values ('00000000-0000-0000-0000-000000000074','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000065','{"pieces":[{"piece_id":"M","quantity":3,"points":[[0,0],[5,0],[0,5]]}]}');
SQL
cat > jobs-b <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select spec.reject($q$insert into public.nesting_jobs(id,workshop_id,lay_id,attempt_no,params)
    values ('00000000-0000-0000-0000-000000000075','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000065',2,'{"pieces":[{"piece_id":"M","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}')$q$,'23505');
commit;
SQL
pair jobs
sql <<'SQL'
do $$ begin
    assert (select count(*)=1 from public.nesting_jobs where lay_id='00000000-0000-0000-0000-000000000065');
    assert (select count(*)=1 from public.delivery_outbox where status='pending');
end $$;
SQL

# P1-10. Worker memegang run sebelum API mencoba mencatat event.
# Sisipkan event worker hanya setelah pengamat melihat API menunggu.
cat > worker-bind <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
SQL
cat > api-event <<'SQL'
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','api.note','{}');
SQL
cat > worker-event <<'SQL'
insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','job.tick','{}');
SQL
cp worker-bind events_worker_first-a
cp worker-event events_worker_first-finish
cp api-event events_worker_first-b
echo 'commit;' >> events_worker_first-b
pair events_worker_first

# Urutan sebaliknya. API menulis dua event dalam satu transaksi,
# worker menunggu lalu harus melihat kedua nomor yang telah di-commit.
cp api-event events_api_first-a
cat > events_api_first-finish <<'SQL'
insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','api.confirm','{}');
SQL
cat worker-bind worker-event > events_api_first-b
echo 'commit;' >> events_api_first-b
pair events_api_first
sql <<'SQL'
do $$ begin
    assert (select array_agg(seq order by seq) = array[1,2,3,4,5,6,7]::bigint[]
        and array_agg(event_type order by seq) =
            array['job.progress','job.progress','job.tick','api.note','api.note','api.confirm','job.tick']
        from public.run_events where run_id='00000000-0000-0000-0000-000000000043');
end $$;
SQL

# Ambil klaim pertama lalu biarkan kedaluwarsa. Token disimpan hanya di
# schema uji agar dua sesi dapat mensimulasikan penyelesaian yang terlambat.
sql <<'SQL'
create table spec.claims(k text primary key, tok uuid, ver integer, deadline timestamptz);
grant select, insert on spec.claims to mp_jobs;
create role test_other_jobs login noinherit;
grant mp_jobs to test_other_jobs;

set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
insert into spec.claims select 'old',c.* from mp_private.claim_delivery('00000000-0000-0000-0000-000000000074',1) c;
commit;
select pg_sleep(greatest(0,extract(epoch from deadline-clock_timestamp()))::double precision + 0.05)
from spec.claims where k='old';
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,true)',
    '00000000-0000-0000-0000-000000000074',tok,ver),'STALE_DELIVERY_CLAIM') from spec.claims where k='old';
commit;
SQL

cat > takeover-a <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
insert into spec.claims select 'current',c.* from mp_private.claim_delivery('00000000-0000-0000-0000-000000000074',60) c;
SQL
cat > takeover-b <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
do $$ declare old_claim spec.claims%rowtype; active spec.claims%rowtype;
begin
    select * into strict old_claim from spec.claims where k='old';
    select * into strict active from spec.claims where k='current';
    assert old_claim.tok <> active.tok and active.ver > old_claim.ver;
    perform spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,true)',
        '00000000-0000-0000-0000-000000000074',old_claim.tok,old_claim.ver),'STALE_DELIVERY_CLAIM');
    perform spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,false)',
        '00000000-0000-0000-0000-000000000074',old_claim.tok,active.ver),'STALE_DELIVERY_CLAIM');
    assert (select count(*)=1 from public.delivery_outbox where job_id='00000000-0000-0000-0000-000000000074' and status='sending'
            and version=active.ver and lease_until=active.deadline and attempts=2);
end $$;
commit;
SQL
pair takeover

sql <<'SQL'
set session authorization test_other_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,true)',
    '00000000-0000-0000-0000-000000000074',tok,ver),'STALE_DELIVERY_CLAIM') from spec.claims where k='current';
commit;
reset session authorization;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select mp_private.finish_delivery('00000000-0000-0000-0000-000000000074',tok,ver,true) from spec.claims where k='current';
do $$ begin
    assert (select count(*)=1 from public.delivery_outbox where job_id='00000000-0000-0000-0000-000000000074' and status='sent'
        and attempts=2 and lease_until is null);
end $$;
commit;
SQL

# Selesaikan marker di dua run yang berbeda menggunakan geometri sintetis.
sql <<'SQL'
create function spec.prepare_result(jid uuid) returns void language plpgsql as $$
begin
    update public.nesting_jobs set status='done',progress=100 where id=jid;
    insert into public.markers(workshop_id,lay_id,job_id,length_mm,fabric_width_mm,
            efficiency_pct,placements,payload_hash)
        select workshop_id,lay_id,id,2000,1800,75,
          '[{"piece_id":"M","rotation":0,"points":[[0,0],[5,0],[0,5]]},
            {"piece_id":"M","rotation":0,"points":[[9,0],[14,0],[9,5]]},
            {"piece_id":"M","rotation":0,"points":[[19,0],[24,0],[19,5]]}]',repeat('a',64)
        from public.nesting_jobs where id=jid;
    update public.plan_options set status='ready' where status='nesting';
    assert (select count(*)=1 from public.plan_options where status='ready' and cost->'saved_m'='null'::jsonb);
end $$;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select spec.prepare_result('00000000-0000-0000-0000-000000000074');
commit;
SQL

# API menunggu saat worker menyelesaikan run. Simulasikan pembatalan
# hasil sebelum commit. Status dan nomor event harus ikut dipulihkan.
cp worker-bind events_completion_rollback-a
cp api-event events_completion_rollback-b
echo 'commit;' >> events_completion_rollback-b
cat > events_completion_rollback-finish <<'SQL'
savepoint result;
update public.agent_runs set status='succeeded' where id='00000000-0000-0000-0000-000000000043';
insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','plan.discarded','{}');
set constraints all immediate;
do $$ begin
    assert (select status='ready_for_review' from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select event_type='plan.discarded' from public.run_events where run_id='00000000-0000-0000-0000-000000000043' and seq=8);
end $$;
rollback to result;
SQL
pair events_completion_rollback
sql <<'SQL'
do $$ begin
    assert (select status='running' from public.agent_runs where id='00000000-0000-0000-0000-000000000043');
    assert (select status='planning' from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select event_type='api.note' from public.run_events where run_id='00000000-0000-0000-0000-000000000043' and seq=8);
    assert not exists(select from public.run_events where event_type='plan.discarded');
end $$;
SQL

# Interleaving 1. Koordinator sudah memegang run, pemilik mencoba edit,
# baru kemudian koordinator mengubah status dan menyentuh induk.
cat > complete_first-a <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000043');
select id from public.agent_runs where id='00000000-0000-0000-0000-000000000043' for update;
SQL
cat > complete_first-finish <<'SQL'
update public.agent_runs set status='succeeded' where id='00000000-0000-0000-0000-000000000043';
insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','plan.ready','{}');
do $$ begin
    assert (select count(*)=1 from public.orders where status='ready_for_review');
    perform spec.reject($q$update public.plan_options set status='superseded' where id='00000000-0000-0000-0000-000000000054'$q$,
        'OPTION_REQUIRES_RUN_INVALIDATION');
end $$;
SQL
cat > complete_first-b <<'SQL'
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
update public.orders set status='ready',goal='edit after completion' where id='00000000-0000-0000-0000-000000000031';
commit;
SQL
pair complete_first

# Setelah koreksi, run lama tidak lagi dikunci oleh bind_context. Kedua
# penulis tetap bisa melengkapi riwayat dengan nomor unik tanpa mengubah run.
cat worker-bind worker-event > events_terminal-a
cp api-event events_terminal-b
echo 'commit;' >> events_terminal-b
pair events_terminal
sql <<'SQL'
do $$ begin
    assert (select status='superseded' from public.agent_runs where id='00000000-0000-0000-0000-000000000043');
    assert (select array_agg(seq order by seq) = array[1,2,3,4,5,6,7,8,9,10,11]::bigint[]
        and array_agg(event_type order by seq) filter (where seq>=9) =
            array['plan.ready','job.tick','api.note']
        from public.run_events where run_id='00000000-0000-0000-0000-000000000043');
end $$;

-- Lolos pada dua penulis yang sah tidak boleh memperluas akses lintas tenant/run.
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000002');
select spec.reject($q$insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','api.foreign','{}')$q$,'RUN_NOT_FOUND');
commit;
reset session authorization;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000041');
select spec.reject($q$insert into public.run_events(workshop_id,run_id,event_type,payload)
    values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000043','job.foreign','{}')$q$,'RUN_NOT_FOUND');
commit;
SQL

sql <<'SQL'
do $$ begin
    assert (select status='ready' and version=4 from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select status='superseded' from public.agent_runs where id='00000000-0000-0000-0000-000000000043');
    assert (select status='superseded' from public.plan_options where id='00000000-0000-0000-0000-000000000054');
    assert exists(select from public.markers where job_id='00000000-0000-0000-0000-000000000074');
end $$;
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
values ('00000000-0000-0000-0000-000000000046','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','next',4);
commit;
reset session authorization;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000046');
update public.agent_runs set status='running';
insert into public.plan_options(id,workshop_id,order_id,run_id,code,title)
    values ('00000000-0000-0000-0000-000000000056','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000046','A','new');
insert into public.lays(id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
    values ('00000000-0000-0000-0000-000000000068','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000056',1,'{"M":3,"L":1}',1,3);
update public.plan_options set status='nesting';
insert into public.nesting_jobs(id,workshop_id,lay_id,params)
    values ('00000000-0000-0000-0000-000000000078','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000068','{"pieces":[{"piece_id":"M","quantity":3,"points":[[0,0],[5,0],[0,5]]}]}');
select spec.prepare_result('00000000-0000-0000-0000-000000000078');
commit;
SQL
# Interleaving 2. Pemilik mengunci induk lebih dulu. Hasil lama tidak boleh
# memulihkan status ready_for_review setelah transaksi koreksi selesai.
cat > edit_first-a <<'SQL'
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
select id from public.orders where id='00000000-0000-0000-0000-000000000031' for update;
SQL
cat > edit_first-finish <<'SQL'
update public.orders set status='ready',goal='edit before completion' where id='00000000-0000-0000-0000-000000000031';
SQL
cat > edit_first-b <<'SQL'
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000046');
do $$ begin
    update public.agent_runs set status='succeeded' where id='00000000-0000-0000-0000-000000000046';
    assert not found;
    assert (select status='superseded' from public.agent_runs where id='00000000-0000-0000-0000-000000000046');
end $$;
commit;
SQL
pair edit_first

sql <<'SQL'
do $$ begin
    assert (select status='ready' and version=5 from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select status='superseded' from public.plan_options where id='00000000-0000-0000-0000-000000000056');
    assert not exists(select from public.orders o where status='ready_for_review' and not exists
        (select from public.agent_runs r join public.plan_options p on p.run_id=r.id
         where r.order_id=o.id and r.status='succeeded' and p.status='ready' and p.order_version=o.version));
end $$;
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
values ('00000000-0000-0000-0000-000000000047','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','cancel',5);
commit;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000002');
do $$ begin assert not mp_private.cancel_run('00000000-0000-0000-0000-000000000047'); end $$;
commit;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000001');
do $$ begin
    perform spec.reject($q$update public.agent_runs set status='cancelled' where id='00000000-0000-0000-0000-000000000047'$q$,'42501');
    assert mp_private.cancel_run('00000000-0000-0000-0000-000000000047');
    assert not mp_private.cancel_run('00000000-0000-0000-0000-000000000047');
    assert (select status='ready' from public.orders where id='00000000-0000-0000-0000-000000000031');
end $$;
commit;
SQL
echo 'PASS: penjagaan opsi, pengambilalihan dan pembatalan lintas workshop'
