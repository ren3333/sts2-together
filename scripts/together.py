"""Local STS2 two-seat controller, invoked by the active conversation."""
import ctypes, json, os, re, socket, subprocess, sys, threading, time, hashlib
from pathlib import Path
from seat import Seat, require, Refused, team

CONTENT='bca91150ab0257334f2e6f815e3df848ad3ed5a1fd14c5bb99b4637feb7d4e59'

def link_version(folder):
    require(folder.resolve()==folder.absolute() and {x.name for x in folder.iterdir()}=={'TogetherLink.dll','TogetherLink.json'},'独立桥接目录变化')
    for f in folder.iterdir():
        require(f.is_file() and f.resolve()==f.absolute(),'桥接文件路径变化')
    digest=hashlib.sha256((folder/'TogetherLink.dll').read_bytes()).hexdigest()
    require(LINK_MANIFEST.get(digest)==hashlib.sha256((folder/'TogetherLink.json').read_bytes()).hexdigest(),'桥接版本或清单变化')
    return digest

def saved():
    if not SAVE.exists():return None
    p=json.loads(SAVE.read_text('utf-8-sig'))
    return {'act':p['current_act_index']+1,'players':len(p['players']),'nodes':len(p.get('visited_map_coords',[]))}

def status(s):
    chat=s.get('chat') or {}
    ext=chat.get('together') or {}
    require(ext.get('v')==1 and ext.get('session'),'未加载 TogetherLink，停止提交')
    return ext

def ticket(s):
    c=s.get('controlled') or {}
    d=s.get('decision') or {}
    require(team(s) and s.get('mode')=='Host' and s.get('phase')=='ai_decision' and s.get('actionable') is True,'没有多人队友决策')
    require(c.get('kind')=='ai' and c.get('solo_climb') is False and c.get('net_id') and d.get('net_id')==c['net_id'],'不是队友席')
    require(d.get('kind') and d.get('id') and s.get('token'),'无效快照')
    if d['kind']=='combat':
        require((s.get('run') or {}).get('room') in ('Monster','Elite','Boss') and (s.get('combat') or {}).get('hand') is not None,'战斗已经结束或尚未就绪')
    return [status(s)['session'],c['net_id'],d['id'],d['kind'],s['token']]

def can_chat(s):
    # Conversation remains available during transitions. Never widen decision permissions.
    return team(s) or (s.get('mode')=='Host' and s.get('phase')=='paused' and bool(s.get('run'))) or (
        s.get('phase')=='menu' and (s.get('menu') or {}).get('title')=='NMultiplayerLoadGameScreen'
        and (saved() or {}).get('players')==2)

class Player(Seat):
    def revote(self,p):
        s=self.look()
        ext=status(s)
        route=ext.get('route')
        require(team(s) and s.get('phase')=='ai_busy' and s.get('mode')=='Host' and not s.get('decision')
                and s['chat']['capable'] and not s['chat']['unread'],'当前不能改票，先看状态和消息')
        require(route and route['id']==p['id'] and route['seat']==s['controlled']['net_id'],'本轮投票已变化或结束')
        i=p['choice']
        require(type(i)==int and 0<=i<len(route['options']) and i!=route['current'],'请选择另一条可走的路线')
        obj=dict(_session=ext['session'],_revote=route['id'],_seat=route['seat'],choice=i)
        result=self._rpc('decide',decision=obj,wait=False)
        require(result.get('ok') is True and result.get('detail')=='revote queued','没有收到改票确认')
        for _ in range(18):
            time.sleep(.15)
            v=view(self.look())
            updated=v.get('route')
            if v['session']!=ext['session'] or v.get('floor')!=s['run']['floor'] or v.get('inbox') or v.get('ticket'):break
            if updated and updated['id']!=route['id']:
                if updated['seat']==route['seat'] and updated['options']==route['options'] and updated['current']==i:
                    return {'changed':True,'next':v}
                break
        return {'changed':None,'next':v}

    def resume(self):
        require((saved() or {}).get('players')==2,'未找到双人存档')
        before=SAVE.read_bytes()
        s=self.look()
        sid=status(s)['session']
        for screen,button in [('main','multiplayer'),('multiplayer','load'),('other','confirm')]:
            menu=s.get('menu') or {}
            require(status(s)['session']==sid and s['chat']['capable'] and not s['chat']['unread']
                    and s['phase']=='menu' and s.get('actionable') and menu.get('screen')==screen
                    and SAVE.read_bytes()==before,'界面或存档已变，停止续局')
            if screen=='other':
                require(menu.get('title')=='NMultiplayerLoadGameScreen','不在多人读档确认页')
            options=[o for o in s['options'] if o.get('kind')=='button' and o.get('id')==button and o.get('enabled')]
            require(len(options)==1,'没有匹配的多人读档按钮')
            r=self._rpc('choose',index=options[0]['index'],wait=False)
            require(isinstance(r,dict) and r.get('ok') is True,'未确认菜单操作，先看状态')
            for _ in range(30):
                time.sleep(.25)
                s=self.look()
                if (s.get('menu') or {}).get('screen')!=screen and (s.get('actionable') or team(s)):break
        return view(s)

    def read_only(self,session,seq):
        s=self.look()
        require(can_chat(s) and session==status(s)['session'] and any(m['seq']==seq for m in s['chat']['pending']),'消息已失效')
        return self._rpc('chat_send',session=session,together_read=seq)
    def send(self,session,text,seq):
        s=self.look()
        require(can_chat(s) and session==status(s)['session'],'不在同一游戏')
        pending=s['chat']['pending']
        require((seq is None and not pending) or any(m['seq']==seq for m in pending),'请先看最新消息')
        require(0<len(text.strip())<=200,'需要非空短句')
        return self._rpc('chat_send',text=text,reply_to=seq or 0)
    def submit(self,key,answer):
        s=self.look()
        require(ticket(s)==key,'决策或状态已变化，先重新看牌')
        require(s['chat']['capable'] and s['chat']['unread']==0,'先处理插话或检查监听')
        require(tuple(key[:3]) not in self.used,'禁止重发')
        self.used.add(tuple(key[:3]))
        obj=dict(answer,_session=key[0],_seat=key[1],_id=key[2],_kind=key[3])
        r=self._rpc('decide',decision=obj,wait=False)
        require(isinstance(r,dict) and r.get('ok')==True and '('+key[2]+')' in r.get('detail',''),'未确认接收，不得重发')
        return key[2]
    def action(self,key,move):
        s=self.look()
        require(ticket(s)==key and key[3]=='combat' and s['combat']['side']=='Player','战斗状态已变化')
        board=s['combat']
        if move=={'end':True}:act={'type':'end_turn'}
        else:
            require(set(move)<= {'card','enemy','potion'} and (('card' in move)!=('potion' in move)),'每次只做一个动作')
            if 'card' in move:
                cards=[c for c in board['hand'] if c['index']==move['card'] and c['playable']]
                require(len(cards)==1,'该手牌不可用')
                c=cards[0]
                require(len({(x['id'],x.get('cost'),x.get('upgraded')) for x in board['hand'] if x['name']==c['name']})==1,'同名卡不同属性')
                act=dict(type='play_card',card_name=c['name'])
                require(c['needs_target']==('enemy' in move),'核对目标')
            else:
                p=move['potion']
                require(p and p+' |' in s['decision']['prompt'].split('遗物:')[0].split('队友:')[0],'缺少己方药水')
                act=dict(type='use_potion',potion_name=p,target='Self')
            if 'enemy' in move:
                require(any(e['index']==move['enemy'] and e['alive'] for e in board['enemies']),'敌人已离场')
                act['target']='#'+str(move['enemy'])
        return self.submit(key,{'actions':[act]})
    def choice(self,key,answer):
        s=self.look()
        require(ticket(s)==key,'旧选择')
        kind=key[3]
        text=clean(s['decision'])
        if kind=='shop':
            require(set(answer)=={'choices'} and type(answer['choices']) is list,'商店需要 choices')
            ids=answer['choices']
        elif kind=='card_selection':
            require(set(answer)=={'indices'} and type(answer['indices']) is list,'卡牌多选需要 indices')
            ids=answer['indices']
            bounds=re.findall(r'选(\d+)~(\d+)张',text)
            require(bounds and int(bounds[-1][0])<=len(ids)<=int(bounds[-1][1]),'选择数量不符')
        else:
            require(kind in ('card_reward','map','event','treasure_relic','rest','hextech_rune','bundle_select'),'当前选择需先检查协议')
            require(set(answer)=={'choice'} or (kind=='rest' and set(answer)=={'choice','upgrade_indices'}),'字段与选择不符')
            ids=[answer['choice']]
            if kind=='rest':
                require(not re.search(r'(?m)^'+str(ids[0])+r'\. [^\n]*\[不可用\]',text),'休息选项不可用')
                upgrades=answer.get('upgrade_indices',[])
                require(type(upgrades) is list and len(upgrades)==len(set(upgrades)),'升级索引有误')
                for i in upgrades:
                    require(type(i)==int and re.search(r'(?m)^- '+str(i)+r'\. ',text),'升级索引变化')
        options={int(i) for i in re.findall(r'(?m)^(\d+)\. ',text)}
        if kind=='bundle_select':options={int(i) for i in re.findall(r'(?m)^(\d+): ',text)}
        if kind=='card_reward':options.add(-1)
        require(len(ids)==len(set(ids)) and all(type(i)==int and i in options for i in ids),'选项不在当前列表')
        return self.submit(key,answer)

def clean(d):
    return d.get('prompt','').split('【可用工具】')[0].split('[玩家最近聊天]')[0].replace('\r','').strip()

def view(s):
    ext=status(s); ch=s['chat']; run=s.get('run') or {}
    v={'phase':s['phase'],'chat_ready':ch.get('capable'),'session':ext['session'],
       'counts':{k:n for k,n in ext.items() if k not in ('session','v','route_api','route','route_error')},'room':run.get('room'),'floor':run.get('floor'),
       'route_api':ext.get('route_api',0)}
    if ext.get('route_error'):v['route_error']=ext['route_error']
    if s.get('blocked_by')=='modal':v['modal']=s['notes'][-1]
    if s.get('menu'):
        m=s['menu'];v['screen']=m.get('screen')
        if m.get('lobby'):v['players']=[(p.get('name'),p.get('ready')) for p in m['lobby']['players']]
    if can_chat(s):v['inbox']=ch['pending']
    if not team(s):return v
    if s['phase']=='ai_busy' and ext.get('route') and not s.get('decision'):v['route']=ext['route']
    d=s.get('decision') or {}
    if s.get('last_decision'):v['feedback']=s['last_decision']
    if d and d.get('kind')=='combat' and run.get('room') not in ('Monster','Elite','Boss'):
        return v
    if d:
        v['ticket']=ticket(s)
        v['age']=d.get('age_seconds')
        desc=clean(d)
        if d['kind']=='combat':
            board=s['combat']
            v.update({k:board[k] for k in ('round','player','hand','enemies')})
            v['potions']=desc.partition('药水:')[2].split('遗物:')[0][:350]
            v['partner']=desc.partition('队友:')[2].split('敌人:')[0][:490]
        else:v['options']=desc
    return v

def follow(a,proven,seconds):
    end=time.monotonic()+seconds
    while True:
        s=a.look()
        if s['chat']['pending'] or ((s.get('decision') or {}).get('id') not in (None,proven)) or time.monotonic()>=end:return view(s)
        time.sleep(.32)

def sequence(a,p):
    # Follow an explicit short plan only while the same room, turn and targets stay intact.
    s=a.look()
    require(ticket(s)==p['ticket'] and p['ticket'][3]=='combat','战斗变化')
    moves=p['moves']
    require(isinstance(moves,list) and 1<=len(moves)<=4,'每次计划一至四步')
    def scope(t):
        c=t.get('combat') or {}
        run=t.get('run') or {}
        return (run.get('floor'),run.get('room'),c.get('round'),(t.get('controlled') or {}).get('net_id'),
                [(e['index'],e['id'],e['alive']) for e in c.get('enemies',[])])
    original=scope(s)
    accepted=[]
    for item in moves:
        if s['chat']['unread'] or scope(s)!=original:break
        require('card' not in item,'连续出牌请用牌名，不能沿用上一步索引')
        if 'name' in item:
            require(set(item)<={'name','enemy'},'步数参数错误')
            found=[x for x in s['combat']['hand'] if x['name']==item['name'] and x['playable']]
            if not found:break
            item=dict(item);del item['name'];item['card']=found[0]['index']
        try:got=a.action(ticket(s),item)
        except Refused:
            s=a.look()
            break
        accepted.append(got)
        # Last move needs no blocking wait. Recheck before issuing any new plan.
        if len(accepted)==len(moves):
            s=a.look()
            break
        end=time.monotonic()+2.8
        while True:
            time.sleep(.24)
            s=a.look();d=s.get('decision') or {}
            if s['chat']['unread'] or d.get('id') not in (None,got) or time.monotonic()>=end:break
        f=s.get('last_decision') or {}
        if (d.get('kind')!='combat' or d.get('id')==got or f.get('id')!=got or f.get('dropped')
            or not f.get('valid') or 'end' in item or status(s)['session']!=p['ticket'][0]):break
    return {'accepted':accepted,'next':view(s)}

def line(a,op,p):
    if op=='revote':return a.revote(p)
    if op=='resume':return a.resume()
    if op=='read':a.read_only(p['session'],p['seq'])
    elif op=='say':a.send(p['session'],p['text'],p.get('seq'))
    elif op=='plan':return sequence(a,p)
    elif op in ('play','choose'):
        key=p['ticket']
        confirmed=a.action(key,p['move']) if op=='play' else a.choice(key,p['answer'])
        return {'accepted':confirmed,'next':follow(a,confirmed,2.4)}
    elif op=='wait':return follow(a,None,22)
    else:require(op=='look','未知命令')
    return view(a.look())

def channel(process,a,stop,chat):
    # Two independent authenticated, read-only channels. Losing one socket must not look like a complete detachment.
    seq=0
    while not stop.is_set() and process.poll() is None:
        try:
            with socket.create_connection(('127.0.0.1',a.cfg['AgentBridgePort']),timeout=15) as sock, sock.makefile('rb') as inp:
                while not stop.is_set() and process.poll() is None:
                    req=dict(id=1,token=a.cfg['AgentBridgeToken'],call='sts2_chat_poll' if chat else 'sts2_state',args=dict(after_seq=seq,wait_seconds=4) if chat else {})
                    sock.sendall((json.dumps(req)+'\n').encode())
                    raw=inp.readline(2**21)
                    if not raw:break
                    res=json.loads(raw)
                    if not res.get('ok'):return
                    if chat:seq=json.loads(res['result']['text']).get('seq',seq)
                    stop.wait(.08 if chat else 2)
        except (OSError,ValueError,KeyError):pass
        stop.wait(.35)

def maximize(pid):
    user=ctypes.windll.user32
    cb=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def visit(h,_):
        owner=ctypes.c_ulong()
        handle=ctypes.c_void_p(h)
        user.GetWindowThreadProcessId(handle,ctypes.byref(owner))
        if owner.value==pid and user.IsWindowVisible(handle) and user.GetWindowTextLengthW(handle)>0:
            user.ShowWindowAsync(handle,3)
            return False
        return True
    user.EnumWindows(cb(visit),0)

def main():
    if sys.stdout:sys.stdout.reconfigure(encoding='utf-8')
    if sys.stdin:sys.stdin.reconfigure(encoding='utf-8-sig')
    op=sys.argv[1] if len(sys.argv)>1 else 'status'
    setup()
    a=Player(CFG)
    if op=='start':return launch(a)
    if op=='status':
        result={'save':saved(),'game':'closed'}
        try:
            s=a.look()
            result['game']=view(s)
        except ConnectionRefusedError:pass
    else:
        result=line(a,op,json.loads(sys.stdin.readline()) if op in ('say','read','play','choose','plan','revote') else {})
    print(json.dumps(result,ensure_ascii=False,separators=(',',':')))


def setup():
    global GAME, SAVE, CFG, PORT, LINK_MANIFEST
    import winreg
    root=Path(__file__).resolve().parents[1]
    local=root/'build/local.json'
    require(local.is_file(),'请先运行 build.ps1')
    data=json.loads(local.read_text('utf-8-sig'))
    GAME=Path(data['game'])
    LINK_MANIFEST={data['dll']:data['manifest']}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam\ActiveProcess') as k:
        account=winreg.QueryValueEx(k,'ActiveUser')[0]
    require(account>0,'请登录 Steam')
    user=Path(os.environ['APPDATA'])/'SlayTheSpire2/steam'/str(76561197960265728+account)
    SAVE=user/'profile1/saves/current_run_mp.save'
    CFG=user/'mod_data/AiTeammate/settings.json'
    require(CFG.is_file(),'请先让 AiTeammate 生成本机设置')
    PORT=Seat(CFG).cfg['AgentBridgePort']
    require(type(PORT)==int and 1024<=PORT<=65535,'检查端口')
    check()

def check():
    s=Seat(CFG)
    require(s.cfg['AgentBridgePort']==PORT and s.cfg.get('AgentBridgeAllowActions') is True,'检查 Steam 桥接设置')
    require(not (GAME/'override.cfg').exists() and json.loads((GAME/'release_info.json').read_text())['commit']=='cc1f9462','Steam 版本或配置有变，先复验')
    link_version(GAME/'mods/TogetherLink')
    require(hashlib.sha256((GAME/'mods/AiTeammate/lib/0.111.1/AiTeammate.Content.dll').read_bytes()).hexdigest()==CONTENT,'检查队友模组版本')
    return s
def launch(a):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as k:
        steam=winreg.QueryValueEx(k,'SteamExe')[0]
    with socket.socket() as p:
        p.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        p.bind(('127.0.0.1',PORT))
    query="Get-Process SlayTheSpire2 -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $env:STS2_TARGET_EXE} | Select-Object -ExpandProperty Id"
    ps=['powershell.exe','-NoProfile','-NonInteractive','-Command']
    def pid():
        return subprocess.run(ps+[query],env=dict(os.environ,STS2_TARGET_EXE=str(GAME/'SlayTheSpire2.exe')),capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW).stdout.strip()
    n=pid()
    if not n:
        subprocess.Popen([steam,'-applaunch','2868840','--quiet'])
        for _ in range(90):
            time.sleep(1)
            n=pid()
            if n:break
    require(n.isdigit(),'请检查 Steam 登录和启动提示')
    proc=subprocess.Popen(ps+['Wait-Process -Id '+str(int(n))],creationflags=subprocess.CREATE_NO_WINDOW)
    stop=threading.Event()
    try:
        for _ in range(120):
            if proc.poll() is not None:return
            try:
                status(a.look())
                break
            except (OSError,ValueError):time.sleep(1)
        else:raise Refused('连接超时')
        for chat in (True,False):
            threading.Thread(target=channel,args=(proc,a,stop,chat),daemon=True).start()
        maximize(int(n))
        proc.wait()
    finally:stop.set()
if __name__=='__main__':
    try:main()
    except Refused as e:sys.exit(str(e))
    except (ValueError,TypeError,OSError,KeyError,IndexError):sys.exit('检查 Steam 游戏及连接，不重复提交。')
