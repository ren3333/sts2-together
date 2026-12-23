"""A narrow AiTeammate v2.5.1 client. No API calls, screenshots or file logs."""
import socket, json
from pathlib import Path

class Refused(Exception): pass

def require(test, reason):
    if not test: raise Refused(reason)

def team(s):
    c=s.get('controlled') or {}
    if s.get('mode')=='Host' and c.get('kind')=='ai' and c.get('solo_climb') is False:
        return True
    lobby=(s.get('menu') or {}).get('lobby') or {}
    return (s.get('phase')=='char_select' and lobby.get('host') is True
            and lobby.get('singleplayer') is False and lobby.get('ai_in_lobby') is True
            and len(lobby.get('players',[]))==2)

class Seat:
    def __init__(self,path):
        self.cfg=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        cfg=self.cfg
        for key in ['EnablePersonalityGrowth','EnableLongTermMemory','EnableDecisionLog','EnableTrafficLog','EnableVoice','EnableScreenshotTool','AgentChatFallbackToBackend','AutoLaunchAgentSession']:
            require(cfg.get(key) is False,'请先在测试配置关闭 '+key)
        require(cfg.get('AgentBridgeToken') and cfg.get('EnableAgentBridge') and cfg.get('AgentChatToDsh'),'需要已验证的本机桥接及聊天配置')
        require(cfg.get('AgentFallbackSeconds')==0,'请禁用静默回退')
        require(not any(v for k,v in cfg.items() if k.endswith('ApiKey')),'试玩不使用内置模型密钥')
        require(cfg.get('EnableSoloClimb') is False,'请关闭单人自动爬塔')
        self.used=set()

    def _rpc(self,name,**args):
        require(name in ('state','chat_poll','chat_send','decide','choose'),'没有这个能力')
        with socket.create_connection(('127.0.0.1',self.cfg['AgentBridgePort']),timeout=32) as conn:
            conn.sendall((json.dumps(dict(id=1,call='sts2_'+name,token=self.cfg['AgentBridgeToken'],args=args))+'\n').encode())
            r=json.loads(conn.makefile('rb').readline(2**21))
            require(r.get('ok'), '桥接拒绝请求，重新观察局面')
            out=r['result']['text']
            try: return json.loads(out)
            except json.JSONDecodeError:return out

    def look(self): return self._rpc('state')
