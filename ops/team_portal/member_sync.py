"""Windows team client. Explicit enrollment, no SSH or server credentials."""
import ctypes
import getpass
import http.cookiejar
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPCookieProcessor, ProxyHandler
from .sync_client import NoRedirect, run, SyncBusy, linked_path

SITE = 'https://team.bitflows.cn'
OPTIONS = {'ai', 'wechat', 'feishu'}


class EnrollmentError(RuntimeError):
    pass


def explain_http(path, error):
    stages = {'/api/storage/health':'检查网站','/api/login':'网站登录',
              '/api/me':'核对登录身份','/api/token':'申请同步凭据'}
    try:
        with error:
            data = json.loads(error.read(2048))
        reason = data.get('error') if isinstance(data, dict) else None
    except (ValueError, OSError):
        reason = None
    hint = '请把这行错误发给管理员，不要发送密码。'
    if path == '/api/login' and reason == '账号或密码错误':
        hint = '账号或密码错误。请用当前网站密码，检查输入法、大小写和粘贴空格。'
    elif error.code == 429:
        hint = '请求过于频繁，请等一分钟再试。'
    elif reason in ('请先登录','会话校验失败，请刷新'):
        hint = '登录会话校验失败。请检查电脑时间和网站入口。'
    elif reason in ('重复请求头','需要 HTTPS','来源不允许','缺少网页来源','未配置的代理来源'):
        hint = '请求来源校验失败，请管理员检查网站入口配置。'
    return f"{stages.get(path,'网站请求')}未完成（HTTP {error.code}）。{hint}"


def protect(data, decrypt=False):
    """DPAPI current-user scope, no UI, no machine-wide key."""
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('ptr', ctypes.c_void_p)]
    raw = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(raw))
    dest = Blob()
    lib = ctypes.windll.crypt32
    f = lib.CryptUnprotectData if decrypt else lib.CryptProtectData
    if not f(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest)):
        raise OSError('Windows credential storage failed')
    try:
        return ctypes.string_at(dest.ptr, dest.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.ptr))


def enroll(uid, password, opener=None):
    client = opener or build_opener(ProxyHandler({}), NoRedirect(),
                                    HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def call(path, body=None, csrf=''):
        data = None if body is None else json.dumps(body).encode()
        req = Request(SITE + path, data, {'Content-Type':'application/json',
                      'Origin':SITE, 'X-CSRF-Token':csrf})
        try:
            with client.open(req, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            if path == '/api/logout':
                raise
            raise EnrollmentError(explain_http(path,error)) from None
    h = call('/api/storage/health')
    if (h.get('service') != 'agentos-portal' or h.get('mode') != 'cloud'
            or not h.get('https_entry') or not h.get('instance')):
        raise ValueError('无法确认团队 HTTPS 入口。')
    # A device token changes the next local Feishu round. Prove server support
    # before submitting the password or creating a token. Never delete a binding.
    from .onboarding import needs_feishu_budget
    if needs_feishu_budget() and h.get('feishu_device_budget') is not True:
        raise EnrollmentError('网站尚未确认飞书设备额度权限。为保留本机采集，暂不接入。请管理员先核对网站补丁，无需重填密钥。')
    csrf = call('/api/login', {'id':uid, 'password':password})['csrf']
    try:
        user = call('/api/me')['user']
        if user['id'] != uid or user['role'] not in ('member','admin'):
            raise ValueError('请使用本人账号。')
        if h.get('personal_device'):
            key = call('/api/token', {'scope':'personal-device'}, csrf)['token']
            if not key.startswith('device_'):raise ValueError('未获得个人设备凭据')
        elif user['role']=='member':
            print('旧网站凭据权限不限上传，请尽快升级网站。')
            key = call('/api/token', {}, csrf)['token']
        else:
            raise ValueError('管理员设备接入需要先升级网站至 3.0.2')
        return {'user_id':uid,'token':key,'expected_instance':h['instance'],
                'device':'win_'+secrets.token_hex(12)}
    finally:
        try:
            call('/api/logout', {}, csrf)
        except OSError:
            pass


def validate(root, sources):
    if not sources or not set(sources) <= OPTIONS:
        raise ValueError('同步范围只接受 ai、wechat、feishu。')
    if (not root.is_absolute() or root.parts[-3:] != ('spaces','me','raw')
            or not root.is_dir() or any(linked_path(p)
                                        for p in (root,*root.parents))):
        raise ValueError('请选择本人已有的本机 AgentOS 归档目录 spaces\\me\\raw，不能使用链接。')


def setup(home, binding, current=None):
    default = Path(current['roots']['raw']) if current else Path.home()/'AgentOS'/'spaces'/'me'/'raw'
    print('仅同步已有本机归档，不会启动采集器。地址', SITE)
    path = input(f'输入 demo 试用虚构对话，或粘贴本人的 raw 完整路径，回车使用 {default}\n').strip().strip('"')
    root = Path(__file__).resolve().parents[2]/'demo'/'spaces'/'me'/'raw' if path=='demo' else Path(path or default)
    sources = sorted(set(input('要上传哪些历史和后续对话？用空格分隔 ai wechat feishu，留空取消\n').split()))
    validate(root, sources)
    if not all((root/s).is_dir() and not linked_path(root/s) for s in sources):
        raise ValueError('部分来源尚未生成归档或使用了链接，请只选择已有的本机归档。')
    profile = {'roots':{'raw':str(root)},'sources':sources,'state_dir':str(home)}
    with tempfile.TemporaryDirectory(dir=home) as temp:
        preview = run(dict(profile,state_dir=temp),dry_run=True)
    print('预览（未上传）', preview['conversations'],'个会话，',preview['files'],
          '个关联附件，超限或格式错误', preview['failed'],'项。')
    if not preview['conversations']:
        raise ValueError('没有可识别会话，未绑定。')
    uid = current['user_id'] if current else input('本人网站登录账号（普通成员）\n').strip()
    print('将持续上传到', SITE, uid, sources, '。请确认自己有权上传。')
    print('请核对网站共享范围，3.2.0 起默认固定版本，仅持续共享会跟随新消息。缩小范围不会删除已上传资料。')
    if not current:
        print('将申请长期个人接口凭据，可管理本人同步、复盘、分类与飞书配置，改密不会撤销。')
    if not uid or input('确认保存并授权同步请输入网站账号，其他输入取消\n').strip() != uid:
        return False
    if current:
        current.update(profile)
        tmp=binding.with_suffix('.tmp')
        tmp.write_bytes(protect(json.dumps(current).encode()))
        tmp.replace(binding)
        print('已保存。下轮同步使用新范围。')
        return True
    profile.update(enroll(uid,getpass.getpass('网站密码（不显示，不保存）: ')))
    with binding.open('xb') as f:
        f.write(protect(json.dumps(profile).encode()))
    return True


def cycle(home):
    profile = json.loads(protect((home/'binding.dat').read_bytes(),True))
    profile.update(url=SITE, state_dir=str(home),include_files=False,_bound_archive=True)
    from .device_status import report
    from .sync_client import request
    checked=False
    def send(p,path,body=None):
        nonlocal checked
        response=request(p,path,body)
        if path=='/api/sync/status':
            # run_locked has verified both instance and member before this call.
            checked=True
            if response.get('enabled'):
                report(p,'running')
        return response
    try:
        result = run(profile,send=send,client_updates=sys.argv[1:]==['once'])
    except SyncBusy:
        raise
    except (ValueError,OSError,RuntimeError,KeyError):
        if checked:report(profile,'failed',1)
        raise
    if checked:
        failures=result.get('failed',0)
        report(profile,'paused' if result.get('paused') else 'failed' if failures else 'ok',failures)
    return {'account':profile['user_id'],'sources':profile['sources'],
            **{k:result.get(k,0) for k in ('conversations','files','uploaded','failed','unchanged','paused','notebook')}}


def main():
    if sys.platform!='win32' or sys.version_info < (3,10):
        raise SystemExit('请使用 Windows 和 Python 3.10 或更高版本。')
    home = Path(os.environ['LOCALAPPDATA'])/'AgentOS-TeamSync'
    home.mkdir(exist_ok=True)
    binding = home/'binding.dat'
    args = sys.argv[1:]
    if args==['status']:
        print((home/'status.txt').read_text('utf-8') if (home/'status.txt').exists() else '尚无同步结果。')
        return
    if args==['scope'] and binding.exists():
        setup(home,binding,json.loads(protect(binding.read_bytes(),True)))
        return
    if args not in (['start'],['watch'],['once']):
        raise SystemExit('请使用 start、watch、once 或 status。')
    if not binding.exists():
        if args!=['start']:
            raise SystemExit('请先双击 start.cmd 完成绑定。')
        try:
            if not setup(home,binding):
                return
        except (ValueError, EnrollmentError) as error:
            raise SystemExit(str(error)) from None
        except OSError as error:
            raise SystemExit('未完成绑定，请检查网络、账号密码及 Windows 用户权限。HTTP '+str(getattr(error,'code','-'))) from None
    while True:
        try:
            result = cycle(home)
            info = json.dumps(result,ensure_ascii=False)
        except SyncBusy:
            return
        except (ValueError, OSError, RuntimeError, KeyError) as error:
            info = '未完成，请检查账号绑定、归档路径或网络。'+type(error).__name__
        line = time.strftime('%Y-%m-%d %H:%M:%S ')+info
        (home/'status.txt').write_text(line,encoding='utf-8')
        if sys.stdout:
            print(line,flush=True)
        if args==['once']:
            return
        time.sleep(600)


if __name__=='__main__':
    main()
