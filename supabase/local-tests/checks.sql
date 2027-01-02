do $$ begin
  if current_database() <> 'mp_local_test' then raise exception 'LOCAL ONLY'; end if;
end $$;
reset role;
grant mp_api to test_api, test_bad;
grant mp_jobs to test_jobs;
grant mp_api,mp_jobs to test_mixed;
grant mp_onboard to test_operator;
-- Semua ekspektasi dijalankan dengan hak pemanggil di database sementara ini.
create schema spec;
grant usage on schema spec to public;
create function spec.reject(stmt text, reason text) returns void
language plpgsql as $$
begin
    begin
        execute stmt;
    exception when others then
        if sqlstate = reason or sqlerrm = reason then return; end if;
        raise;
    end;
    raise exception 'Expected rejection: % for %',reason,stmt;
end
$$;
do $$ begin
    assert (select count(*)=14 and bool_and(relrowsecurity and relforcerowsecurity)
        from pg_class where relnamespace = 'public'::regnamespace and relkind='r');
    assert not exists(select from pg_roles where rolname in ('mp_api','mp_jobs','mp_onboard')
        and (rolbypassrls or rolcanlogin or rolsuper));
    assert not exists(select from pg_proc where pronamespace='mp_private'::regnamespace
        and (has_function_privilege('anon',oid,'EXECUTE') or has_function_privilege('authenticated',oid,'EXECUTE')));
end $$;
begin;
insert into auth.users select ('00000000-0000-0000-0000-00000000000'||i)::uuid from generate_series(1,5) i;
insert into public.workshops (id,name,end_allowance_cm,buffer_pct,max_layers,max_marker_len_m)
values ('00000000-0000-0000-0000-000000000011','A',2,3,50,10),('00000000-0000-0000-0000-000000000012','B',2,3,50,10);
insert into public.profiles (id,workshop_id,role,display_name,active)
values ('00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000011','owner','A',true),('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000012','owner','B',true),
       ('00000000-0000-0000-0000-000000000003','00000000-0000-0000-0000-000000000011','cutter','C',true),('00000000-0000-0000-0000-000000000004','00000000-0000-0000-0000-000000000011','owner','D',false);
insert into public.pattern_templates (id,workshop_id,style,revision,label,sizes,source_ref)
values ('00000000-0000-0000-0000-000000000021','00000000-0000-0000-0000-000000000011','kaos','1','Kaos','["M","L"]','test'),('00000000-0000-0000-0000-000000000022','00000000-0000-0000-0000-000000000012','kaos','1','Kaos','["M"]','test');
insert into public.suppliers (workshop_id,name,fabric_type,width_cm,price_per_m,is_regular,destination_ref)
values ('00000000-0000-0000-0000-000000000011','supplier A','cotton',180,45000,true,'mock');
do $$
begin
  begin
    insert into public.suppliers (workshop_id,name,fabric_type,width_cm,price_per_m,is_regular,destination_ref)
    values ('00000000-0000-0000-0000-000000000011','supplier B','Cotton',180,47000,true,'mock');
    raise exception 'duplicate supplier';
  exception when unique_violation then null; end;
  assert not exists (select from pg_class where relnamespace='public'::regnamespace and relkind='r' and
    (has_table_privilege('anon', oid, 'SELECT,INSERT,UPDATE,DELETE')
    or has_table_privilege('authenticated', oid, 'SELECT,INSERT,UPDATE,DELETE')
    or has_table_privilege('service_role', oid, 'SELECT,INSERT,UPDATE,DELETE')));
end $$;
commit;

set session authorization test_operator;
set role mp_onboard;
select mp_private.onboard_owner('00000000-0000-0000-0000-000000000005','Demo','Owner',2,3,20,10,'1','vendor','cotton',180,45000,'mock') as demo \gset
do $$ begin
    perform spec.reject($q$select mp_private.onboard_owner('00000000-0000-0000-0000-000000000005','Duplicate','Demo',2,3,20,10,'1','v','cotton',180,45000,'mock')$q$,'23505');
    perform spec.reject('select * from public.orders','42501');
end $$;
reset session authorization;
do $$ begin
    assert (select count(*)=3 from public.workshops);
    assert (select count(*)=3 from public.pattern_templates where workshop_id=(select workshop_id from public.profiles where id='00000000-0000-0000-0000-000000000005'));
end $$;
set session authorization test_bad;
set role mp_api;
do $$ begin perform spec.reject($q$select mp_private.bind_context('00000000-0000-0000-0000-000000000001')$q$,'INVALID_RUNTIME_LOGIN'); end $$;
reset session authorization;
set session authorization test_mixed;
set role mp_api;
do $$ begin perform spec.reject($q$select mp_private.bind_context('00000000-0000-0000-0000-000000000001')$q$,'INVALID_RUNTIME_LOGIN'); end $$;
reset session authorization;
set session authorization test_api;
set role mp_api;
begin;
do $$ begin
    assert not exists(select from public.orders);
    assert not exists(select from public.profiles);
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000001');
    perform spec.reject($q$select mp_private.bind_context('00000000-0000-0000-0000-000000000002')$q$,'CONTEXT_ALREADY_BOUND');
    perform spec.reject($q$select mp_private.onboard_owner('00000000-0000-0000-0000-000000000005','x','x',2,3,20,10,'1','v','cotton',180,45000,'mock')$q$,'42501');
    perform spec.reject('select * from mp_private.pending_runs()','42501');
    perform spec.reject('select destination_ref from public.suppliers','42501');
end $$;
do $$
begin
  assert (select count(*)=1 from public.workshops);
  assert (select count(*)=1 from public.profiles);
  assert (select count(*)=1 from public.pattern_templates);
  begin
    update public.profiles set role = 'owner';
    raise exception 'profile mutation';
  exception when insufficient_privilege then null; end;
  begin
    insert into public.orders (workshop_id,created_by) values ('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000002');
    raise exception 'cross tenant';
  exception when insufficient_privilege then null; end;
  begin
    insert into public.orders (workshop_id,created_by,template_ref_id) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000022');
    raise exception 'bad FK';
  exception when foreign_key_violation then null; end;
  begin
    insert into public.orders (workshop_id,created_by) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000003');
    raise exception 'forged actor';
  exception when insufficient_privilege then null; end;
end $$;
insert into public.orders (id,workshop_id,created_by,template_ref_id,fabric_type,fabric_width_cm,needed_by,stated_total,status)
values ('00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000001','00000000-0000-0000-0000-000000000021','cotton',180,current_date+10,4,'ready');
insert into public.order_items (workshop_id,order_id,size,qty) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','M',2),('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','L',1);
do $$ begin
  assert (select version=1 from public.orders where id='00000000-0000-0000-0000-000000000031');
  begin
    set constraints all immediate;
    raise exception 'mismatch accepted';
  exception when check_violation then
    assert sqlerrm='TOTAL_CONFIRM_REQUIRED';
  end;
end $$;
update public.orders set confirmed_total_version=version where id='00000000-0000-0000-0000-000000000031';
insert into public.request_keys (workshop_id,actor_id,operation,key,request_hash)
values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000001','order','a',repeat('a',64));
delete from public.request_keys;
do $$ begin assert (select count(*)=1 from public.request_keys); end $$;
commit;

begin;
set local role mp_api;
do $$ begin assert not exists(select from public.orders); end $$;
commit;
begin;
do $$ begin perform mp_private.bind_context('00000000-0000-0000-0000-000000000002'); end $$;
do $$ begin assert not exists(select from public.orders); end $$;
commit;
begin;
do $$ begin perform mp_private.bind_context('00000000-0000-0000-0000-000000000003'); end $$;
do $$ begin assert not exists(select from public.orders); assert (select count(*)=1 from public.profiles); end $$;
commit;
begin;
do $$ begin perform mp_private.bind_context('00000000-0000-0000-0000-000000000004'); end $$;
do $$ begin assert not exists(select from public.orders); assert not exists(select from public.profiles); end $$;
commit;
begin;
do $$ begin perform mp_private.bind_context('00000000-0000-0000-0000-000000000001'); end $$;
update public.order_items set qty=3 where order_id='00000000-0000-0000-0000-000000000031' and size='M';
update public.orders set goal='test' where id='00000000-0000-0000-0000-000000000031';
do $$ begin assert (select version=2 and confirmed_total_version is null from public.orders where id='00000000-0000-0000-0000-000000000031'); end $$;


insert into public.orders(id,workshop_id,created_by) values ('00000000-0000-0000-0000-000000000032','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000001');
-- Draf, tenggat kedaluwarsa, konflik versi, bahan tanpa pemasok dan pemalsuan status.
do $$ declare
    q text := $q$insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
        values ('00000000-0000-0000-0000-000000000041','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','test',2)$q$;
begin
    perform spec.reject(replace(q,'00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000032'),'ORDER_NOT_READY');
    perform spec.reject(replace(q,'test'',2','test'',1'),'VERSION_CONFLICT');
    update public.orders set needed_by=current_date-2 where id='00000000-0000-0000-0000-000000000031';
    perform spec.reject(q,'INVALID_DEADLINE');
    update public.orders set needed_by=current_date+10,fabric_type='linen' where id='00000000-0000-0000-0000-000000000031';
    perform spec.reject(q,'PRICE_REQUIRED');
    update public.orders set fabric_type='cotton',stated_total=10 where id='00000000-0000-0000-0000-000000000031';
    perform spec.reject(q,'TOTAL_CONFIRM_REQUIRED');
    update public.orders set stated_total=4 where id='00000000-0000-0000-0000-000000000031';
    perform spec.reject($q$update public.orders set status='locked' where id='00000000-0000-0000-0000-000000000031'$q$,'42501');
    perform spec.reject($q$update public.orders set status='planning' where id='00000000-0000-0000-0000-000000000031'$q$,'42501');
    update public.pattern_templates set consumption_m_per_piece=0.65;
    execute q;
    perform spec.reject(q,'ORDER_NOT_READY');
    assert (select status='planning' and version=2 from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select input_snapshot->>'price_per_m'='45000' and input_snapshot->>'total_qty'='4' from public.agent_runs where id='00000000-0000-0000-0000-000000000041');
    update public.workshops set max_layers=1, buffer_pct=9;
    update public.pattern_templates set consumption_m_per_piece=null;
end $$;
insert into public.run_events(workshop_id,run_id,event_type,payload) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000041','run.started','{}');
commit;
reset session authorization;
\echo PASS API, role, onboarding, versi, snapshot, validasi run, isolasi
set session authorization test_jobs;
set role mp_jobs;
begin;
do $$ begin
    assert not exists(select from public.agent_runs);
    assert (select count(*)=1 from mp_private.pending_runs());
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000011');
    assert not exists(select from public.orders);
end $$;
commit;
begin;
do $$ begin
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000041');
    assert (select count(*)=1 from public.orders);
    perform spec.reject('select * from public.profiles','42501');
    perform spec.reject('select customer_label,source_path from public.orders','42501');
    perform spec.reject($q$update public.orders set status='ready_for_review'$q$,'42501');
    perform spec.reject($q$update public.agent_runs set status='succeeded'$q$,'INVALID_RUN_TRANSITION');
    assert not mp_private.valid_placements('[{"piece_id":"x","rotation":90,"points":[[0,0],[5,0],[0,5]]}]');
    assert not mp_private.valid_placements('[{}]');
    assert not mp_private.valid_placements('[{"piece_id":"x","rotation":0,"points":[[0,0],[5,0],["0",5]]}]');
end $$;
update public.agent_runs set status='running' where id='00000000-0000-0000-0000-000000000041';
insert into public.plan_options (id,workshop_id,order_id,run_id,code,title)
values ('00000000-0000-0000-0000-000000000051','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000041','A','A'),('00000000-0000-0000-0000-000000000052','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000041','B','B');
do $$ declare
    q text := $q$insert into public.lays(workshop_id,option_id,position,ratio,layers,est_marker_length_m)
                values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000051',1,'{"M":2}',51,2)$q$;
begin
    assert (select inputs->>'max_layers'='50' from public.plan_options where id='00000000-0000-0000-0000-000000000051');
    perform spec.reject(q,'LAY_LIMIT_EXCEEDED');
    perform spec.reject(replace(q,'51,2)','1,11)'),'LAY_LIMIT_EXCEEDED');
    perform spec.reject(replace(replace(q,'51,2)','1,2)'),':2',':"2"'),'23514');
end $$;
insert into public.lays (id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
values ('00000000-0000-0000-0000-000000000061','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000051',1,'{"M":1}',3,2),('00000000-0000-0000-0000-000000000062','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000051',2,'{"L":1}',1,2),
       ('00000000-0000-0000-0000-000000000063','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000052',1,'{"M":2,"L":2}',1,2);
do $$ begin
    perform spec.reject($q$update public.plan_options set status='nesting' where id='00000000-0000-0000-0000-000000000052'$q$,'LAY_QUANTITY_MISMATCH');
    perform spec.reject($q$update public.agent_runs set status='succeeded'$q$,'RUN_INCOMPLETE');
end $$;
update public.plan_options set status='nesting' where id='00000000-0000-0000-0000-000000000051';
update public.agent_runs set status='waiting_nesting';


insert into public.nesting_jobs(id,workshop_id,lay_id,params)
values ('00000000-0000-0000-0000-000000000071','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000061','{"pieces":[{"piece_id":"M","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}'),
       ('00000000-0000-0000-0000-000000000072','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000062','{"pieces":[{"piece_id":"L","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}');
do $$
declare first_claim record; second_claim record;
begin
    perform spec.reject('select lease_token from public.delivery_outbox','42501');
    perform spec.reject('select * from mp_private.lock_delivery(''00000000-0000-0000-0000-000000000071'')','42501');
    perform spec.reject($q$update public.delivery_outbox set status='sent'$q$,'42501');
    perform spec.reject($q$select mp_private.claim_delivery('00000000-0000-0000-0000-000000000071',0)$q$,'INVALID_LEASE_TTL');
    select * into first_claim from mp_private.claim_delivery('00000000-0000-0000-0000-000000000071');
    select * into second_claim from mp_private.claim_delivery('00000000-0000-0000-0000-000000000072');
    perform spec.reject($q$select mp_private.claim_delivery('00000000-0000-0000-0000-000000000071')$q$,'DELIVERY_NOT_DUE');
    perform spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,true)',
        '00000000-0000-0000-0000-000000000071',second_claim.claim_token,first_claim.claim_version),'STALE_DELIVERY_CLAIM');
    perform spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,true)',
        '00000000-0000-0000-0000-000000000071',first_claim.claim_token,first_claim.claim_version-1),'STALE_DELIVERY_CLAIM');
    perform mp_private.finish_delivery('00000000-0000-0000-0000-000000000071',first_claim.claim_token,first_claim.claim_version,true);
    perform spec.reject(format('select mp_private.finish_delivery(%L,%L,%s,false)',
        '00000000-0000-0000-0000-000000000071',first_claim.claim_token,first_claim.claim_version),'STALE_DELIVERY_CLAIM');
    perform mp_private.finish_delivery('00000000-0000-0000-0000-000000000072',second_claim.claim_token,second_claim.claim_version,false,'REDIS_DOWN',0);
    select * into second_claim from mp_private.claim_delivery('00000000-0000-0000-0000-000000000072');
    perform mp_private.finish_delivery('00000000-0000-0000-0000-000000000072',second_claim.claim_token,second_claim.claim_version,true);
    assert (select count(*)=2 and sum(attempts)=3 from public.delivery_outbox where status='sent');
end $$;
do $$ begin
    assert (select count(*)=2 and min(attempts)=1 from public.delivery_outbox);
    assert (select bool_and(task_id=id::text and task_id=params->>'job_id') from public.nesting_jobs);
    perform spec.reject($q$insert into public.nesting_jobs(workshop_id,lay_id,params,attempt_no)
       values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000061','{"pieces":[{"piece_id":"M","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}',2)$q$,'23505');
    perform spec.reject($q$update public.plan_options set status='ready' where id='00000000-0000-0000-0000-000000000051'$q$,'OPTION_INCOMPLETE');
end $$;

update public.nesting_jobs set status='running',progress=40;
update public.nesting_jobs set status='queued',retry_count=1,progress=0 where id='00000000-0000-0000-0000-000000000071';
update public.nesting_jobs set status='running' where id='00000000-0000-0000-0000-000000000071';
do $$ declare
    q text := $q$insert into public.markers(workshop_id,lay_id,job_id,length_mm,fabric_width_mm,efficiency_pct,placements,payload_hash)
        values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000061','00000000-0000-0000-0000-000000000071',1000,1800,80,'[{"piece_id":"M","rotation":180,"points":[[0,0],[5,0],[0,5]]}]',repeat('a',64))$q$;
begin
    perform spec.reject(q,'MARKER_JOB_NOT_DONE');
    perform spec.reject($q$update public.nesting_jobs set status='queued',retry_count=3 where id='00000000-0000-0000-0000-000000000071'$q$,'INVALID_RETRY');
    update public.nesting_jobs set status='done',progress=100;
    begin
        set constraints all immediate;
        raise exception 'done without marker';
    exception when check_violation then assert sqlerrm='MISSING_MARKER'; end;
    perform spec.reject(replace(q,',1800,',',1700,'),'MARKER_DIMENSIONS');
    perform spec.reject(replace(q,',1000,',',10001,'),'MARKER_DIMENSIONS');
    perform spec.reject(replace(q,'"M"','"unmatched"'),'PLACEMENT_MISMATCH');
    execute q;
    execute replace(replace(replace(replace(q,'00000000-0000-0000-0000-000000000061','00000000-0000-0000-0000-000000000062'),'00000000-0000-0000-0000-000000000071','00000000-0000-0000-0000-000000000072'),',1000,1800,80,',',2000,1800,60,'),'"M"','"L"');
    perform spec.reject($q$insert into public.nesting_jobs(workshop_id,lay_id,params,attempt_no)
        values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000061','{"pieces":[{"piece_id":"M","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}',2)$q$,'23505');
    perform spec.reject($q$update public.nesting_jobs set status='running'$q$,'JOB_ALREADY_FINAL');
    perform spec.reject($q$update public.plan_options set status='ready',cost='{"fabric_m":"5.24","cost_rp":1}' where id='00000000-0000-0000-0000-000000000051'$q$,'COST_MISMATCH');
    perform spec.reject($q$update public.plan_options set status='ready',efficiency_pct=70 where id='00000000-0000-0000-0000-000000000051'$q$,'EFFICIENCY_MISMATCH');
end $$;
update public.plan_options set status='ready' where id='00000000-0000-0000-0000-000000000051';
update public.plan_options set status='failed' where id='00000000-0000-0000-0000-000000000052';
do $$ begin
    assert (select efficiency_pct=72 and cost @> '{"fabric_m":"5.24","cost_rp":235800,"baseline_m":"2.60","saved_m":"-2.64","saved_rp":-118800}'
        from public.plan_options where id='00000000-0000-0000-0000-000000000051');
    perform spec.reject($q$update public.plan_options set status='locked' where id='00000000-0000-0000-0000-000000000051'$q$,'INVALID_OPTION_TRANSITION');
    perform spec.reject($q$update public.plan_options set cost='{}' where id='00000000-0000-0000-0000-000000000051'$q$,'INVALID_OPTION_TRANSITION');
    perform spec.reject('delete from public.run_events','42501');
end $$;
update public.agent_runs set status='running';
commit;
reset session authorization;
-- Simulasi kesalahan internal di fixture. Opsi siap, tetapi run masih berjalan.
begin;
update public.orders set status='ready_for_review' where id='00000000-0000-0000-0000-000000000031';
select spec.reject('set constraints check_review_order immediate','REVIEW_REQUIRES_READY_OPTION');
rollback;
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000041');
update public.agent_runs set status='succeeded';
insert into public.run_events (workshop_id,run_id,event_type,payload) values ('00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000041','plan.ready','{}');
do $$ begin
    assert (select count(*)=2 and max(seq)=2 from public.run_events);
    assert (select count(*)=1 from public.orders where status='ready_for_review');
    assert not exists(select from mp_private.pending_runs());
    perform spec.reject($q$update public.plan_options set status='superseded' where id='00000000-0000-0000-0000-000000000051'$q$,'OPTION_REQUIRES_RUN_INVALIDATION');
    assert (select count(*)=1 from public.plan_options where status='ready');
end $$;
commit;
reset session authorization;
\echo PASS job, outbox, geometri, biaya, status, event, retry

set session authorization test_api;
set role mp_api;
begin;
do $$ begin
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000002');
    assert not mp_private.cancel_run('00000000-0000-0000-0000-000000000041');
    assert not exists(select from public.markers);
    assert not exists(select from public.agent_runs);
    assert not exists(select from public.run_events);
end $$;
commit;
begin;
do $$ begin
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000001');
    assert (select count(*)=2 from public.markers);
end $$;
insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
    values ('00000000-0000-0000-0000-000000000042','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000001','production','deterministic','replan',2);
do $$ begin
    assert (select status='superseded' from public.agent_runs where id='00000000-0000-0000-0000-000000000041');
    assert (select status='superseded' from public.plan_options where id='00000000-0000-0000-0000-000000000051');
end $$;
commit;
reset session authorization;
set session authorization test_jobs;
set role mp_jobs;
begin;
do $$ begin
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000042');
    assert not exists(select from public.markers);
    assert not exists(select from public.run_events);
    assert (select count(*)=1 from public.agent_runs);
    perform spec.reject($q$select mp_private.claim_delivery('00000000-0000-0000-0000-000000000071')$q$,'DELIVERY_UNAVAILABLE');
end $$;
update public.agent_runs set status='running';
insert into public.plan_options(id,workshop_id,order_id,run_id,code,title)
    values ('00000000-0000-0000-0000-000000000053','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000031','00000000-0000-0000-0000-000000000042','A','new');
insert into public.lays(id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
    values ('00000000-0000-0000-0000-000000000064','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000053',1,'{"M":3,"L":1}',1,3);
update public.plan_options set status='nesting';
insert into public.nesting_jobs(id,workshop_id,lay_id,params)
    values ('00000000-0000-0000-0000-000000000073','00000000-0000-0000-0000-000000000011','00000000-0000-0000-0000-000000000064','{"pieces":[{"piece_id":"M","quantity":3,"points":[[0,0],[5,0],[0,5]]}]}');
commit;
reset session authorization;
set session authorization test_api;
set role mp_api;
begin;
do $$ begin perform mp_private.bind_context('00000000-0000-0000-0000-000000000001'); end $$;
update public.orders set status='ready',goal='correction' where id='00000000-0000-0000-0000-000000000031';
do $$ begin
    assert (select version=3 from public.orders where id='00000000-0000-0000-0000-000000000031');
    assert (select status='superseded' from public.agent_runs where id='00000000-0000-0000-0000-000000000042');
    assert (select status='superseded' from public.plan_options where id='00000000-0000-0000-0000-000000000053');
    assert (select status='cancelled' from public.nesting_jobs where id='00000000-0000-0000-0000-000000000073');
end $$;
commit;
reset session authorization;
set session authorization test_jobs;
set role mp_jobs;
begin;
do $$ begin
    perform mp_private.bind_context('00000000-0000-0000-0000-000000000042');
    assert (select count(*)=1 from public.delivery_outbox where status='cancelled');
    perform spec.reject($q$update public.nesting_jobs set status='done',progress=100$q$,'JOB_ALREADY_FINAL');
    assert not exists(select from mp_private.pending_runs());
end $$;
commit;
reset session authorization;
\echo PASS perencanaan ulang, pembatalan otomatis dan hasil terlambat


-- Angka dari web/src/lib/fixtures/production-plan.json, opsi A.
-- Poligon disederhanakan untuk uji agregasi biaya. Tidak menjalankan Sparrow.
insert into public.pattern_templates(id,workshop_id,style,revision,label,sizes,source_ref,consumption_m_per_piece)
values ('00000000-0000-0000-0000-000000000023','00000000-0000-0000-0000-000000000012','kaos','2','Kaos','["S","M","L","XL","XXL"]','test',0.65);
insert into public.suppliers(workshop_id,name,fabric_type,width_cm,price_per_m,is_regular,destination_ref)
values ('00000000-0000-0000-0000-000000000012','regular','Combed 30s',180,45000,true,'mock'),('00000000-0000-0000-0000-000000000012','other','Combed 30s',180,41000,false,'mock');
set session authorization test_api;
set role mp_api;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000002');
insert into public.orders (id,workshop_id,created_by,template_ref_id,fabric_type,fabric_width_cm,needed_by,stated_total,status)
values ('00000000-0000-0000-0000-000000000033','00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000023','Combed 30s',180,current_date+10,125,'ready');
insert into public.order_items (workshop_id,order_id,size,qty)
values ('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','S',30),('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','M',45),('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','L',40),('00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','XL',10);
insert into public.agent_runs(id,workshop_id,order_id,requested_by,kind,orchestrator,goal,order_version)
    values ('00000000-0000-0000-0000-000000000045','00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','00000000-0000-0000-0000-000000000002','production','deterministic','fixture',1);
commit;
reset session authorization;
update public.suppliers set price_per_m=46000 where workshop_id='00000000-0000-0000-0000-000000000012';
set session authorization test_jobs;
set role mp_jobs;
begin;
select mp_private.bind_context('00000000-0000-0000-0000-000000000045');
update public.agent_runs set status='running';
insert into public.plan_options(id,workshop_id,order_id,run_id,code,title)
    values ('00000000-0000-0000-0000-000000000055','00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000033','00000000-0000-0000-0000-000000000045','A','fixture');
insert into public.lays(id,workshop_id,option_id,position,ratio,layers,est_marker_length_m)
    values ('00000000-0000-0000-0000-000000000066','00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000055',1,'{"S":3,"M":4,"L":4,"XL":1}',10,7),
           ('00000000-0000-0000-0000-000000000067','00000000-0000-0000-0000-000000000012','00000000-0000-0000-0000-000000000055',2,'{"M":1}',5,1);
update public.plan_options set status='nesting';
insert into public.nesting_jobs(id,workshop_id,lay_id,params)
    select id,'00000000-0000-0000-0000-000000000012',lay,'{"pieces":[{"piece_id":"X","quantity":1,"points":[[0,0],[5,0],[0,5]]}]}'::jsonb
    from (values ('00000000-0000-0000-0000-000000000076'::uuid,'00000000-0000-0000-0000-000000000066'::uuid),('00000000-0000-0000-0000-000000000077'::uuid,'00000000-0000-0000-0000-000000000067'::uuid)) as x(id,lay);
update public.nesting_jobs set status='done',progress=100;
insert into public.markers(workshop_id,lay_id,job_id,length_mm,fabric_width_mm,efficiency_pct,placements,payload_hash)
    select '00000000-0000-0000-0000-000000000012',lay,job,len,1800,eff,'[{"piece_id":"X","rotation":0,"points":[[0,0],[5,0],[0,5]]}]',repeat('b',64)
    from (values ('00000000-0000-0000-0000-000000000066'::uuid,'00000000-0000-0000-0000-000000000076'::uuid,7176.4,82.04),('00000000-0000-0000-0000-000000000067'::uuid,'00000000-0000-0000-0000-000000000077'::uuid,742.3,64.8)) x(lay,job,len,eff);
update public.plan_options set status='ready',efficiency_pct=81.19,
    cost='{"fabric_m":"78.05","cost_rp":3512250,"baseline_m":"81.25","saved_m":"3.20","saved_rp":144000}';
update public.agent_runs set status='succeeded';
do $$ begin
    assert (select count(*)=1 from public.plan_options where efficiency_pct=81.19
        and cost->>'saved_pct'='3.94' and inputs->>'price_per_m'='45000');
end $$;
select cost,efficiency_pct from public.plan_options;
commit;
reset session authorization;
\echo PASS 125 kaos, 2 marker, harga langganan dan perubahan harga selama run

reset role;
select version();
select count(*) as tables, count(*) filter (where relrowsecurity and relforcerowsecurity) as secured from pg_class where relnamespace='public'::regnamespace and relkind='r';
select count(*) as policies from pg_policies where schemaname='public';
select count(*) as indexes from pg_indexes where schemaname='public';
select contype, count(*) from pg_constraint where connamespace = 'public'::regnamespace group by contype;
