import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import catalog
import deploy


class CatalogTests(unittest.TestCase):
    def test_every_app_has_an_explicit_boolean_production_status(self):
        apps=catalog.select()
        self.assertEqual(len(apps),21)
        self.assertTrue(all(type(app.get('production')) is bool for app in apps))
        self.assertTrue(any(not app.get('enabled',True) for app in apps))

    def test_kisalora_group_is_fully_isolated(self):
        with mock.patch.object(catalog,'read',wraps=catalog.read) as reader:
            apps=catalog.select('kisalora',enabled_only=True)
        self.assertEqual([a['name'] for a in apps],['kisalora'])
        app=apps[0]
        self.assertIs(app['production'],True)
        self.assertEqual(app.get('requires'),[])
        self.assertFalse(app.get('databases'))
        self.assertFalse(app.get('proxy'))
        self.assertFalse(app.get('proxy_hosts'))
        paths=[str(call.args[0].relative_to(ROOT)) for call in reader.call_args_list]
        self.assertTrue(all(p=='projects/index.yml' or p.startswith('projects/kisalora/') for p in paths))

    def test_kisalora_templates_support_redis_encryption_and_multi_provider_platform(self):
        role_tpl=ROOT/'roles/applications/kisalora-setup/templates'
        env_tpl=(role_tpl/'.env.j2').read_text(encoding='utf-8')
        compose_tpl=(role_tpl/'docker-compose.yml.j2').read_text(encoding='utf-8')
        nginx_tpl=(role_tpl/'nginx-internal.conf.j2').read_text(encoding='utf-8')
        for required in (
            'TZ=',
            'SECRETS_ENCRYPTION_KEY=',
            'CACHE_BACKEND=',
            'REDIS_URL=',
            'REDIS_REQUIRED=',
            'AI_PROVIDER_MODE=',
            'AI_LLM_PROVIDER_MODE=',
            'DODO_MODERATION_MODE=',
            'DODO_RESTRICTED_MEDIA_APPROVED=',
            'DODO_PAYMENTS_API_KEY_LIVE=',
            'DODO_PRODUCT_TOPUP_MEGA_LIVE=',
        ):
            self.assertIn(required,env_tpl)
        for obsolete in (
            'FAL_KEY=','FAL_WEBHOOK_ENABLED=','OPENROUTER_API_KEY=',
            'ELEVENLABS_WEBHOOK_SECRET=','GOOGLE_APPLICATION_CREDENTIALS=',
            'VERTEX_MAX_JOB_MICRO_USD=','ALIBABA_MAX_JOB_MICRO_USD=',
            'DODO_PAYMENTS_API_KEY_TEST=','DODO_BUSINESS_ID_TEST=',
            'DODO_PRODUCT_SUB_STARTER_TEST=','DODO_PRODUCT_TOPUP_MEGA_TEST=',
            'DODO_PRODUCT_PASS_PROJECT_TEST=','IMPORT_PORTABLE_MAX_BYTES=',
        ):
            self.assertNotIn(obsolete,env_tpl)
        self.assertIn('container_name: kisalora-redis',compose_tpl)
        self.assertIn('--maxmemory-policy allkeys-lru',compose_tpl)
        self.assertIn('--save ""',compose_tpl)
        self.assertIn('--appendonly no',compose_tpl)
        self.assertIn('redis.env',compose_tpl)
        self.assertIn('--max-old-space-size=384',compose_tpl)
        self.assertIn('proxy_set_header CF-Connecting-IP $remote_addr;',nginx_tpl)
        self.assertIn('real_ip_header CF-Connecting-IP;',nginx_tpl)
        self.assertIn('proxy_read_timeout 180s;',nginx_tpl)
        self.assertIn('nle-export',nginx_tpl)
        self.assertIn('seamless-loop',nginx_tpl)

    def test_catalog_production_status_is_independent_from_runtime_environment(self):
        original=catalog.read
        def nonproduction_catalog(path):
            value=original(path)
            if path.name=='app.yml' and path.parent.name=='aldera-tech':
                value['production']=False
            return value
        with mock.patch.object(catalog,'read',side_effect=nonproduction_catalog):
            app=catalog.select(app='aldera-tech')[0]
        template=(ROOT/app['env_template']).read_text()
        self.assertIn('NODE_ENV=production',template)
        self.assertIs(app['production'],False)

    def test_catalog_rejects_non_boolean_production_status(self):
        original=catalog.read
        def malformed(path):
            value=original(path)
            if path.name=='app.yml' and path.parent.name=='sistertika-uty-api':
                value['production']='false'
            return value
        with mock.patch.object(catalog,'read',side_effect=malformed):
            with self.assertRaisesRegex(ValueError,'production status must be a boolean'):
                catalog.select(app='sistertika-uty-api')

    def test_plan_exposes_catalog_production_status(self):
        result=subprocess.run([sys.executable,'scripts/catalog.py','plan','--group','uty'],
                              cwd=ROOT,capture_output=True,text=True,check=True)
        data=json.loads(result.stdout)
        self.assertEqual(data['production_status'],
                         {'sistertika-uty-api':False,'sistertika-uty-web':False})

    def test_uty_selection_reads_no_other_group(self):
        with mock.patch.object(catalog,'read',wraps=catalog.read) as reader:
            apps=catalog.select('uty',enabled_only=True)
        self.assertEqual({a['name'] for a in apps},{'sistertika-uty-api','sistertika-uty-web'})
        paths=[str(call.args[0].relative_to(ROOT)) for call in reader.call_args_list]
        self.assertTrue(all(p=='projects/index.yml' or p.startswith('projects/uty/') for p in paths))

    def test_missing_or_mismatched_target_fails_before_deployment(self):
        for group,app in [('', ''),('missing',''),('uty','guardian-lab')]:
            with self.subTest(group=group,app=app),self.assertRaises(ValueError):
                catalog.select(group,app,require_target=True)

    def test_groups_are_independent_of_github_owner(self):
        apps=catalog.select('lomba')
        self.assertEqual({a['name'] for a in apps},{'ruang-tenang-api','ruang-tenang-web','satu-platform','guardian-lab','guardian-lab-ai','peat-guard','vector-web'})
        self.assertEqual(next(a for a in apps if a['name']=='guardian-lab')['repo_owner'],'DeryWahyu')

    def test_disabled_apps_are_visible_but_not_deployed(self):
        self.assertIn('panca-trivia',{a['name'] for a in catalog.select('personal')})
        self.assertNotIn('panca-trivia',{a['name'] for a in catalog.select('personal',enabled_only=True)})
        with self.assertRaises(ValueError):catalog.select(app='panca-trivia',enabled_only=True)

    def test_staging_router_requires_explicit_selection(self):
        self.assertNotIn('aldera-router-staging',{a['name'] for a in catalog.select('alderatech',enabled_only=True,default_only=True)})
        self.assertEqual(catalog.select(app='aldera-router-staging',enabled_only=True)[0]['name'],'aldera-router-staging')

    def test_domain_aliases_are_not_lost(self):
        api=catalog.select(app='sistertika-uty-api')[0]
        self.assertEqual(set(catalog.domains(api)),{'sistertika-api.alfian-gading.my.id','api.sistertika.com'})

    def test_retired_apps_cannot_be_selected(self):
        for name in ('posyandu','materi-ku','ruang-istirahat','tech-talk','campus-project-hub-api','campus-project-hub-web',
                     'pos-soto-saben','lelang-fashion-web','location-based-presence-web'):
            with self.subTest(app=name),self.assertRaises(ValueError):catalog.select(app=name)


class LockTests(unittest.TestCase):
    def test_check_uses_a_read_only_status_playbook(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            fake_ssh=root/'ssh.py'
            fake_ssh.write_text("import os,sys\nos.set_blocking(2,False)\nprint('LOCKED '+'a'*48,flush=True)\nsys.stdin.read()\n")
            capture=root/'ansible-args.txt'
            ansible=root/'ansible-playbook'
            ansible.write_text('#!'+sys.executable+"\nimport os,sys\npath=os.environ['ARGS_CAPTURE']\nopen(path,'w').write('\\n'.join(sys.argv[1:]))\n")
            ansible.chmod(0o750)
            source=("import sys,argparse\nfrom unittest import mock\nsys.path.insert(0,"+repr(str(ROOT/'scripts'))+")\nimport deploy\n"
                    "a=argparse.Namespace(operation='check',group='',app='vector-web',service='',destroy_data=False)\n"
                    "with mock.patch.object(deploy,'inventory_host',return_value={}),mock.patch.object(deploy,'ssh_args',return_value=[sys.executable,"+repr(str(fake_ssh))+"]):\n"
                    " sys.exit(deploy.run(a))\n")
            result=subprocess.run(
                [sys.executable,'-c',source],
                env={**os.environ,'PATH':str(root)+os.pathsep+os.environ['PATH'],'ARGS_CAPTURE':str(capture)},
                capture_output=True,text=True,timeout=15,
            )
            self.assertEqual(result.returncode,0,result.stderr)
            command=capture.read_text().splitlines()
            self.assertEqual(command[0],'playbooks/app-status.yml')
            self.assertNotIn('--check',command)

    def test_ssh_nonblocking_stderr_does_not_leak_into_ansible(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            fake_ssh=root/'ssh.py'
            fake_ssh.write_text("import os,sys\nos.set_blocking(2,False)\nprint('LOCKED '+'a'*48,flush=True)\nsys.stdin.read()\n")
            ansible=root/'ansible-playbook'
            ansible.write_text('#!'+sys.executable+"\nimport os,sys\nsys.exit(0 if os.get_blocking(2) else 77)\n")
            ansible.chmod(0o750)
            source=("import sys,argparse\nfrom unittest import mock\nsys.path.insert(0,"+repr(str(ROOT/'scripts'))+")\nimport deploy\n"
                    "a=argparse.Namespace(operation='deploy',group='uty',app='',service='',destroy_data=False)\n"
                    "with mock.patch.object(deploy,'inventory_host',return_value={}),mock.patch.object(deploy,'ssh_args',return_value=[sys.executable,"+repr(str(fake_ssh))+"]):\n"
                    " sys.exit(deploy.run(a))\n")
            result=subprocess.run([sys.executable,'-c',source],env={**os.environ,'PATH':str(root)+os.pathsep+os.environ['PATH']},capture_output=True,text=True,timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_two_entrypoints_share_a_lock_and_valid_inheritance_works(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);locks=root/'locks';locks.mkdir()
            script=(ROOT/'roles/common/files/with-deployment-lock.sh').read_text()
            script=script.replace('/opt/docker-stack/.locks',str(locks)).replace('/opt/docker-stack/.registry',str(root/'registry'))
            path=root/'lock.sh';path.write_text(script);path.chmod(0o750)
            owner=subprocess.Popen(['bash',str(path),'--hold'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                line=owner.stdout.readline().strip();self.assertTrue(line.startswith('LOCKED '),line)
                token=line.split()[1]
                blocked=subprocess.run(['bash',str(path),'true'],env={**os.environ,'INFRA_LOCK_TOKEN':'invalid','INFRA_LOCK_TIMEOUT':'0'},capture_output=True,text=True)
                self.assertNotEqual(blocked.returncode,0)
                nested=subprocess.run(['bash',str(path),'printf','nested-ok'],env={**os.environ,'INFRA_LOCK_TOKEN':token},capture_output=True,text=True,timeout=5)
                self.assertEqual(nested.returncode,0,nested.stderr)
                self.assertEqual(nested.stdout,'nested-ok')
            finally:
                owner.stdin.close();owner.wait(timeout=5);owner.stdout.close();owner.stderr.close()
            self.assertFalse((locks/'holder.json').exists())


spec=importlib.util.spec_from_file_location('resources',ROOT/'roles/common/files/manage-resources.py')
resources=importlib.util.module_from_spec(spec);spec.loader.exec_module(resources)


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.base=Path(self.directory.name)/'applications';self.base.mkdir()
        self.patch_base=mock.patch.object(resources,'BASE',self.base);self.patch_base.start();self.addCleanup(self.patch_base.stop)
        self.patch_state=mock.patch.object(resources.db,'STATE',Path(self.directory.name)/'state.json');self.patch_state.start();self.addCleanup(self.patch_state.stop)

    def test_retirement_validates_entire_set_before_any_mutation(self):
        payload={'confirm_destroy_data':True,'applications':[{'name':'campus-project-hub-api','databases':{'postgres':['pui']}}],
                 'retained_databases':{'postgres':['pui']},'credentials':{}}
        with mock.patch.object(resources,'PublicResources') as api,mock.patch.object(resources.db,'command') as command:
            with self.assertRaisesRegex(ValueError,'retained application'):resources.decommission(payload)
        api.assert_not_called();command.assert_not_called()

    def test_retirement_rejects_an_active_application(self):
        payload={'confirm_destroy_data':True,'applications':[{'name':'guardian-lab'}]}
        with self.assertRaisesRegex(ValueError,'authorized retirement'):resources.decommission(payload)

    def test_retirement_rejects_falsy_string_confirmations(self):
        for bad in (False,None,'','no','false','0','yes-please'):
            with self.subTest(confirm=bad),self.assertRaisesRegex(ValueError,'Explicit data deletion confirmation'):
                resources.decommission({'confirm_destroy_data':bad,'applications':[]})

    def test_retirement_batches_volume_inspection_once(self):
        payload={'confirm_destroy_data':'yes',
                 'applications':[{'name':'campus-project-hub-web'},{'name':'pos-soto-saben','volumes':['pos_soto_saben_storage:/var/www/storage']}],
                 'retained_databases':{},'credentials':{}}
        commands=[]
        def fake_cmd(args,*a,**kw):
            commands.append(args)
            if args[:3]==['docker','volume','ls']:
                return subprocess.CompletedProcess(args,0,stdout='pos_soto_saben_storage\nother_vol\n',stderr='')
            if args[:3]==['docker','volume','inspect']:
                return subprocess.CompletedProcess(args,0,stdout=json.dumps([
                    {'Name':'pos_soto_saben_storage','Labels':{}},
                    {'Name':'other_vol','Labels':{'com.docker.compose.project':'other'}}
                ]),stderr='')
            return subprocess.CompletedProcess(args,0,stdout='',stderr='')
        receipt_dir=Path(self.directory.name)/'state_batch'
        receipt_dir.mkdir(exist_ok=True)
        orig_path=Path
        def patched_path(arg,*rest):
            if arg=='/opt/docker-stack/.state/decommission.json':
                return receipt_dir/'decommission.json'
            if arg in ('/var/log/docker-updates','/opt/docker-stack/backups','/var/backups/docker-stack'):
                return receipt_dir/orig_path(arg).name
            return orig_path(arg,*rest)
        with mock.patch.object(resources,'PublicResources'), \
             mock.patch.object(resources,'inspect_all',return_value=[]), \
             mock.patch.object(resources.db,'command',side_effect=fake_cmd), \
             mock.patch.object(resources,'Path',side_effect=patched_path):
            result=resources.decommission(payload)
        inspect_calls=[c for c in commands if c[:3]==['docker','volume','inspect']]
        self.assertEqual(len(inspect_calls),1)
        self.assertEqual(result[1]['removed_volumes'],['pos_soto_saben_storage'])

    def test_all_vault_examples_parse_and_cover_required_vector_web_keys(self):
        import yaml
        examples=[ROOT/'platform/vault.yml.example',*(ROOT/'projects').glob('*/vault.yml.example')]
        self.assertEqual(len(examples),7)
        for ex in examples:
            data=yaml.safe_load(ex.read_text(encoding='utf-8')) or {}
            self.assertIsInstance(data,dict,str(ex))
            self.assertGreater(len(data),0,str(ex))
        lomba_ex=yaml.safe_load((ROOT/'projects/lomba/vault.yml.example').read_text(encoding='utf-8'))
        self.assertIn('vault_lomba_vector_web_db_password',lomba_ex)
        self.assertIn('vault_lomba_vector_web_better_auth_secret',lomba_ex)

    def test_retirement_rejects_symlinked_application_directory(self):
        (self.base/'posyandu').symlink_to(self.base.parent,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'symlink'):resources.app_directory('posyandu')

    def test_retirement_cleans_exclusive_mysql_user_without_env_file(self):
        payload={'confirm_destroy_data':True,
                 'applications':[{'name':'pos-soto-saben','databases':{'mysql':['pos_soto_saben']}}],
                 'retained_databases':{'mysql':['ruang_tenang']},'credentials':{}}
        sql_calls=[]
        def fake_mysql(sql,*args,**kwargs):
            sql_calls.append(sql)
            if 'SELECT DISTINCT GRANTEE FROM information_schema.SCHEMA_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="'pos_user'@'%'\n",stderr='')
            if 'SELECT DISTINCT TABLE_SCHEMA FROM information_schema.SCHEMA_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="pos_soto_saben\n",stderr='')
            return subprocess.CompletedProcess([],0,stdout='',stderr='')
        with mock.patch.object(resources,'PublicResources') as api, \
             mock.patch.object(resources,'inspect_all',return_value=[]), \
             mock.patch.object(resources.db,'command',return_value=subprocess.CompletedProcess([],0,stdout='',stderr='')), \
             mock.patch.object(resources.db,'mysql',side_effect=fake_mysql), \
             mock.patch.object(resources,'Path',wraps=Path):
            receipt_dir=Path(self.directory.name)/'state'
            receipt_dir.mkdir()
            orig_path=Path
            def patched_path(arg,*rest):
                if arg=='/opt/docker-stack/.state/decommission.json':
                    return receipt_dir/'decommission.json'
                if arg in ('/var/log/docker-updates','/opt/docker-stack/backups','/var/backups/docker-stack'):
                    return receipt_dir/orig_path(arg).name
                return orig_path(arg,*rest)
            with mock.patch.object(resources,'Path',side_effect=patched_path):
                result=resources.decommission(payload)
        self.assertEqual(result[0]['removed_databases'],{'mysql':['pos_soto_saben']})
        self.assertEqual(result[0]['removed_mysql_users'],1)
        self.assertTrue(any('DROP DATABASE IF EXISTS `pos_soto_saben`' in s for s in sql_calls))
        self.assertTrue(any("DROP USER IF EXISTS 'pos_user'@'%'" in s for s in sql_calls))
        api.return_value.remove.assert_called_once()

    def test_retirement_preserves_shared_or_privileged_mysql_users(self):
        payload={'confirm_destroy_data':True,
                 'applications':[{'name':'pos-soto-saben','databases':{'mysql':['pos_soto_saben']}}],
                 'retained_databases':{'mysql':['ruang_tenang']},'credentials':{}}
        sql_calls=[]
        def fake_mysql(sql,*args,**kwargs):
            sql_calls.append(sql)
            if 'SELECT DISTINCT GRANTEE FROM information_schema.SCHEMA_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="'shared_user'@'%'\n'admin_user'@'%'\n'root'@'%'\n",stderr='')
            if "GRANTEE='''shared_user''@''%'''" in sql and 'SCHEMA_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="pos_soto_saben\nruang_tenang\n",stderr='')
            if "GRANTEE='''admin_user''@''%'''" in sql and 'SCHEMA_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="pos_soto_saben\n",stderr='')
            if "GRANTEE='''admin_user''@''%'''" in sql and 'USER_PRIVILEGES' in sql:
                return subprocess.CompletedProcess([],0,stdout="SUPER\n",stderr='')
            return subprocess.CompletedProcess([],0,stdout='',stderr='')
        receipt_dir=Path(self.directory.name)/'state'
        receipt_dir.mkdir(exist_ok=True)
        orig_path=Path
        def patched_path(arg,*rest):
            if arg=='/opt/docker-stack/.state/decommission.json':
                return receipt_dir/'decommission.json'
            if arg in ('/var/log/docker-updates','/opt/docker-stack/backups','/var/backups/docker-stack'):
                return receipt_dir/orig_path(arg).name
            return orig_path(arg,*rest)
        with mock.patch.object(resources,'PublicResources'), \
             mock.patch.object(resources,'inspect_all',return_value=[]), \
             mock.patch.object(resources.db,'command',return_value=subprocess.CompletedProcess([],0,stdout='',stderr='')), \
             mock.patch.object(resources.db,'mysql',side_effect=fake_mysql), \
             mock.patch.object(resources,'Path',side_effect=patched_path):
            result=resources.decommission(payload)
        self.assertEqual(result[0]['removed_mysql_users'],0)
        self.assertTrue(any('DROP DATABASE IF EXISTS `pos_soto_saben`' in s for s in sql_calls))
        self.assertFalse(any('DROP USER' in s for s in sql_calls))

    def test_proxy_cleanup_preserves_domains_of_other_apps(self):
        api=object.__new__(resources.PublicResources)
        api.records=mock.Mock(return_value=iter([]))
        api.npm=mock.Mock(side_effect=[[
            {'id':10,'domain_names':['posyandu.alfian-gading.my.id','keep.example.com'],'forward_host':'same','forward_port':80},
            {'id':11,'domain_names':['uty.example.com']}
        ],{},[{'id':10,'certificate_id':1},{'id':11,'certificate_id':2}],[{'id':1,'domain_names':['*.alfian-gading.my.id']} ]])
        api.remove({'name':'posyandu','proxy':{'domain':'posyandu.alfian-gading.my.id'}})
        update=api.npm.call_args_list[1]
        self.assertEqual(update.args[:2],('nginx/proxy-hosts/10','PUT'))
        self.assertEqual(update.args[2]['domain_names'],['keep.example.com'])
        self.assertEqual(len(api.npm.call_args_list),4)

    def test_proxy_update_normalizes_legacy_response_types(self):
        value=resources.proxy_payload({'domain_names':['api.example.com'],'forward_port':'8080',
            'access_list_id':None,'certificate_id':'12','enabled':1,'ssl_forced':0,'hsts_enabled':None,
            'trust_forwarded_proto':True,'meta':None,'locations':[{'id':'3','proxy_host_id':7,'path':'/v1',
            'forward_scheme':'http','forward_host':'api','forward_port':'9000'}]})
        self.assertIs(value['enabled'],True)
        self.assertIs(value['ssl_forced'],False)
        self.assertIs(value['hsts_enabled'],False)
        self.assertEqual(value['access_list_id'],0)
        self.assertEqual(value['certificate_id'],12)
        self.assertEqual(value['forward_port'],8080)
        self.assertNotIn('proxy_host_id',value['locations'][0])
        self.assertEqual(value['locations'][0]['forward_port'],9000)

    def test_api_error_detail_redacts_credentials(self):
        import io,urllib.error
        error=urllib.error.HTTPError('http://localhost/api/tokens',400,'Bad Request',{},
            io.BytesIO(json.dumps({'error':{'message':'Invalid fixture-sensitive-password'}}).encode()))
        with mock.patch.object(resources.urllib.request,'urlopen',side_effect=error):
            with self.assertRaises(RuntimeError) as caught:
                resources.request('http://localhost/api/tokens','POST',{'secret':'fixture-sensitive-password'})
        self.assertNotIn('fixture-sensitive-password',str(caught.exception))
        self.assertIn('[redacted]',str(caught.exception))

    def test_image_preservation_excludes_other_groups(self):
        (self.base/'sistertika-uty-api').mkdir()
        containers=[{'Name':'/sistertika-uty-api','Image':'sha256:uty','Mounts':[],
                     'Config':{'Labels':{'com.docker.compose.project.working_dir':str(self.base/'sistertika-uty-api'),'com.docker.compose.service':'api'}}},
                    {'Name':'/guardian-lab','Image':'sha256:lomba','Mounts':[],
                     'Config':{'Labels':{'com.docker.compose.project.working_dir':str(self.base/'guardian-lab'),'com.docker.compose.service':'web'}}}]
        with mock.patch.object(resources,'inspect_all',return_value=containers):
            result=resources.preserve_images({'name':'sistertika-uty-api'})
        self.assertTrue(result['preserved'])
        overlay=json.loads((self.base/'sistertika-uty-api/docker-compose.preserve.json').read_text())
        self.assertEqual(overlay,{'services':{'api':{'image':'sha256:uty'}}})

    def test_failed_initialization_remains_pending_on_retry(self):
        state={'databases':{'postgres:router':{'group':'alderatech','app':'router','initialized':False}},'applications':{}}
        resources.db.save_state(state)
        app={'name':'router','group':'alderatech','databases':{'postgres':['router']},
             'database_users':[{'database':'router','username':'router_user','password':'fixture-password'}]}
        def query(sql,*args,**kwargs):
            output='f' if 'rolsuper' in sql else '1'
            return subprocess.CompletedProcess([],0,stdout=output,stderr='')
        with mock.patch.object(resources.db,'environment',return_value={'POSTGRES_USER':'postgres'}),mock.patch.object(resources.db,'pg',side_effect=query):
            result=resources.db.provision([app])
        self.assertEqual(result['needs_initialization'],['router'])
        self.assertNotIn('router:database',result['changed'])

    def test_initialization_marker_does_not_change_other_apps(self):
        resources.db.save_state({'databases':{'postgres:router':{'app':'router','initialized':False},
                                             'postgres:pui':{'app':'pui','initialized':False}},'applications':{}})
        payload=json.dumps({'operation':'initialized','application':{'name':'router'}})
        import io
        with mock.patch.object(sys,'stdin',io.StringIO(payload)):resources.main()
        state=resources.db.read_state()
        self.assertTrue(state['databases']['postgres:router']['initialized'])
        self.assertFalse(state['databases']['postgres:pui']['initialized'])


class DatabaseResetTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.state_path=Path(self.directory.name)/'state.json'
        self.patch_state=mock.patch.object(resources.db,'STATE',self.state_path)
        self.patch_state.start();self.addCleanup(self.patch_state.stop)

    @staticmethod
    def app(**overrides):
        value={'name':'sistertika-uty-api','group':'uty','enabled':True,'production':False,
               'databases':{'postgres':['new_db']},
               'database_users':[{'database':'new_db','username':'new_user','password':'fixture-password'}]}
        value.update(overrides)
        return value

    def test_production_status_blocks_reset_before_database_queries(self):
        with mock.patch.object(resources.db,'database_exists') as exists:
            with self.assertRaisesRegex(ValueError,'DESTROY_DATA=yes confirmation'):
                resources.db.preflight_reset(self.app(production=True))
        exists.assert_not_called()

    def test_disabled_application_blocks_reset_before_database_queries(self):
        with mock.patch.object(resources.db,'database_exists') as exists:
            with self.assertRaisesRegex(ValueError,'enabled applications'):
                resources.db.preflight_reset(self.app(enabled=False))
        exists.assert_not_called()

    def test_existing_unowned_target_blocks_reset(self):
        resources.db.save_state({'databases':{},'applications':{}})
        with mock.patch.object(resources.db,'environment',return_value={'POSTGRES_USER':'postgres'}), \
             mock.patch.object(resources.db,'database_exists',return_value=True):
            with self.assertRaisesRegex(ValueError,'no verified application owner'):
                resources.db.preflight_reset(self.app())

    def test_target_claimed_by_another_app_blocks_reset(self):
        resources.db.save_state({'databases':{
            'postgres:new_db':{'group':'personal','app':'pui','initialized':True}},'applications':{}})
        with mock.patch.object(resources.db,'database_exists') as exists:
            with self.assertRaisesRegex(ValueError,'owned by another application'):
                resources.db.preflight_reset(self.app())
        exists.assert_not_called()

    def test_reset_drops_only_owned_databases_and_preserves_other_claims(self):
        resources.db.save_state({'databases':{
            'postgres:old_db':{'group':'uty','app':'sistertika-uty-api','initialized':True},
            'postgres:other_db':{'group':'personal','app':'pui','initialized':True}},'applications':{}})
        def exists(engine,database):return database=='old_db'
        with mock.patch.object(resources.db,'environment',return_value={'POSTGRES_USER':'postgres'}), \
             mock.patch.object(resources.db,'database_exists',side_effect=exists), \
             mock.patch.object(resources.db,'active_sessions',return_value=0), \
             mock.patch.object(resources.db,'pg') as pg:
            result=resources.db.reset_application(self.app())
        self.assertEqual(result['removed_databases'],[{'engine':'postgres','database':'old_db'}])
        self.assertIn('DROP DATABASE "old_db"',pg.call_args.args[0])
        state=resources.db.read_state()
        self.assertEqual(set(state['databases']),{'postgres:other_db'})

    def test_reset_refuses_active_database_sessions_before_drop(self):
        resources.db.save_state({'databases':{
            'postgres:new_db':{'group':'uty','app':'sistertika-uty-api','initialized':True}},'applications':{}})
        with mock.patch.object(resources.db,'environment',return_value={'POSTGRES_USER':'postgres'}), \
             mock.patch.object(resources.db,'database_exists',return_value=True), \
             mock.patch.object(resources.db,'active_sessions',return_value=1), \
             mock.patch.object(resources.db,'pg') as pg:
            with self.assertRaisesRegex(ValueError,'active connections'):
                resources.db.reset_application(self.app())
        self.assertFalse(any('DROP DATABASE' in call.args[0] for call in pg.call_args_list))
        self.assertIn('postgres:new_db',resources.db.read_state()['databases'])

    def test_dispatch_rejects_production_target_before_opening_vps_lock(self):
        args=type('Args',(),{'operation':'reset-db','group':'','app':'demo','service':'','destroy_data':False})()
        target={'name':'demo','group':'lomba','enabled':True,'production':True,'databases':{'postgres':['demo']}}
        with mock.patch.object(deploy,'select',return_value=[target]), \
             mock.patch.object(deploy,'inventory_host') as inventory:
            with self.assertRaisesRegex(ValueError,'production: false'):
                deploy.run(args)
        inventory.assert_not_called()

    def test_dispatch_rejects_missing_database_before_opening_vps_lock(self):
        args=type('Args',(),{'operation':'reset-db','group':'','app':'demo','service':'','destroy_data':False})()
        target={'name':'demo','group':'lomba','enabled':True,'production':False}
        with mock.patch.object(deploy,'select',return_value=[target]), \
             mock.patch.object(deploy,'inventory_host') as inventory:
            with self.assertRaisesRegex(ValueError,'declared databases'):
                deploy.run(args)
        inventory.assert_not_called()


if __name__=='__main__':unittest.main()
