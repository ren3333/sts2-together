// Local optional bridge extension for AiTeammate.Content 2.5.1 (0.111.1).
using System;
using System.Collections;
using System.Reflection;
using System.Text.Json.Nodes;
using System.Threading;
using Godot;
using HarmonyLib;
using MegaCrit.Sts2.Core.Modding;
using System.Collections.Generic;
using MegaCrit.Sts2.Core.Context;
using MegaCrit.Sts2.Core.Runs;
using MegaCrit.Sts2.Core.GameActions;
using MegaCrit.Sts2.Core.Entities.Players;
using MegaCrit.Sts2.Core.Map;
using MegaCrit.Sts2.Core.Multiplayer.Game;
using MegaCrit.Sts2.Core.Nodes.Screens.Map;

[ModInitializer(nameof(Init))]
public static class TogetherLink {
    const string NS="AiTeammate.AiTeammateCode.";
    static Type Mod(string n)=>Type.GetType(NS+n+", AiTeammate.Content",true);
    static readonly BindingFlags flags=BindingFlags.Static|BindingFlags.NonPublic|BindingFlags.Public;
    static FieldInfo Field(Type t,string n)=>t.GetField(n,flags)??throw new MissingFieldException(n);
    static object Get(object e,string n)=>e.GetType().GetField(n).GetValue(e);
    static Lock chatLock,decisionLock;
    static FieldInfo entries,pending;
    static int fallback, refused, silent, replaced;
    static int faults, combatOnCombat, otherOnCombat, cancelled, empty, cardPlans, endPlans, unknownPlans;
    static readonly string session=Guid.NewGuid().ToString("N");
    static HarmonyMethod Hook(string name)=>new HarmonyMethod(typeof(TogetherLink).GetMethod(name,flags));
    public static void Init(){
        var home=OS.GetUserDataDir().Replace("\\","/");
        if(!home.EndsWith("/SlayTheSpire2"))return;
        gameThread=System.Environment.CurrentManagedThreadId;
        var chat=Mod("Agent.AgentChatRelay");
        if(chat.Assembly.GetName().Version.ToString()!="2.5.1.0")return;
        var broker=Mod("Agent.AgentDecisionBroker");
        entries=Field(chat,"Entries"); pending=Field(broker,"_pending");
        chatLock=(Lock)Field(chat,"Sync").GetValue(null);
        decisionLock=(Lock)Field(broker,"Sync").GetValue(null);
        var h=new Harmony("local.sts2together.link.v1");
        h.Patch(chat.GetMethod("SendReply",flags),prefix:Hook(nameof(Receive)));
        h.Patch(broker.GetMethod("Resolve",flags),prefix:Hook(nameof(Guard)),finalizer:Hook(nameof(Release)));
        h.Patch(broker.GetMethod("RequestAsync",flags),prefix:Hook(nameof(Opening)),postfix:Hook(nameof(Watch)));
        h.Patch(Mod("Decision.DecisionValidator").GetMethod("ApplyFallback"),prefix:Hook(nameof(CountFallback)),postfix:Hook(nameof(Plan)));
        h.Patch(chat.GetMethod("SnapshotJson",flags),postfix:Hook(nameof(Status)));
        RegisterPicker(); GD.Print("TogetherLink 1.3 ready");
    }
    static void Status(JsonObject __result){
        var ext=new JsonObject{["v"]=1,["route_api"]=1,["session"]=session,
            ["local_combat_fallback"]=fallback,["overlapping_requests"]=replaced,
            ["combat_over_combat"]=combatOnCombat,["other_over_combat"]=otherOnCombat,
            ["combat_faults"]=faults,["combat_cancelled"]=cancelled,["combat_empty_reply"]=empty,
            ["fallback_with_card"]=cardPlans,["fallback_end_only"]=endPlans,["fallback_unclassified"]=unknownPlans,
            ["rejected"]=refused,["read_without_reply"]=silent};
        __result["together"]=ext;
        try{
            var map=Ballot(null);
            if(map!=null)ext["route"]=map;
        }catch(Exception e){ext["route_error"]=e.GetType().Name;}
    }
    // Only suspend the teammate panel for the combat pile picker, not ordinary pile browsing.
    static void RegisterPicker(){
        var ui=Mod("Patches.NGamePatch");
        var panel=Field(ui,"_chatRoot");
        var mini=Field(ui,"_minimizedButton");
        ((SceneTree)Engine.GetMainLoop()).NodeAdded+=node=>{
            if(node is not MegaCrit.Sts2.Core.Nodes.Screens.CardSelection.NCombatPileCardSelectScreen picker)return;
            var hidden=new List<Control>();
            void Suspend(){
                if(!GodotObject.IsInstanceValid(picker)||!picker.IsInsideTree())return;
                foreach(var field in new[]{panel,mini}){
                    if(field.GetValue(null) is Control c && GodotObject.IsInstanceValid(c) && c.Visible && c.IsInsideTree()){
                        hidden.Add(c);
                        c.Hide();
                    }
                }
            }
            void Restore(){
                picker.TreeExiting-=Restore;
                foreach(var c in hidden)if(GodotObject.IsInstanceValid(c)&&c.IsInsideTree()&&!c.IsQueuedForDeletion())c.Show();
                hidden.Clear();
            }
            picker.TreeExiting+=Restore;
            Suspend();
            Callable.From(Suspend).CallDeferred();
        };
    }

    static int gameThread;
    static MapSelectionSynchronizer current;
    static string stamp, voteId;
    static int revision;
    // Only expose a still-open two-player fork. Never edit a vote array or use a local click.
    // Called on the main thread from state capture and the authenticated decision action.
    static JsonObject Ballot(JsonObject edit){
        if(System.Environment.CurrentManagedThreadId!=gameThread || NMapScreen.Instance is not { IsOpen:true })return null;
        var run=RunManager.Instance;
        if(run?.NetService?.Type!=NetGameType.Host || run.MapSelectionSynchronizer is not {} sync)return null;
        var state=run.DebugOnlyGetState();
        if(state==null || state.Players.Count!=2 || LocalContext.NetId is not ulong host
            || state.GetPlayer(host) is not {} human || sync.GetVote(human)!=null)return null;
        var manager=Mod("AiTeammateManager");
        var ai=manager.GetProperty("AiPlayer").GetValue(manager.GetProperty("Instance").GetValue(null)) as Player;
        if(ai==null || ai.NetId==host || state.GetPlayer(ai.NetId)!=ai ||
           !(bool)Mod("Compat.AiIdentity").GetMethod("IsAi",new[]{typeof(Player)}).Invoke(null,new object[]{ai}))return null;
        var source=state.MapLocation;
        int gen=sync.MapGenerationCount;
        if(sync.GetVote(ai) is not {} vote || vote.mapGenerationCount!=gen ||
           !source.Equals(typeof(MapSelectionSynchronizer).GetField("_acceptingVotesFromSource",BindingFlags.NonPublic|BindingFlags.Instance).GetValue(sync)))return null;
        var cb=Mod("Decision.ContextBuilder");
        var pts=(IReadOnlyList<MapPoint>)cb.GetMethod("GetTravelableMapPoints",new[]{typeof(Player)}).Invoke(null,new object[]{ai});
        if(pts.Count<2)return null;
        var names=new JsonArray();int from=-1;
        for(int i=0;i<pts.Count;i++){
            if(pts[i].coord==vote.coord)from=i;
            names.Add((string)cb.GetMethod("DescribeMapPoint").Invoke(null,new object[]{pts[i]}));
        }
        if(from<0)return null;
        var key=$"{gen}/{source}/{ai.NetId}/{from}/{names.ToJsonString()}";
        if(current!=sync || stamp!=key){
            current=sync;stamp=key;voteId=session+"-"+(++revision);
        }
        if(voteId==null)return null; // already queued, wait for GetVote to confirm
        var result=new JsonObject{["id"]=voteId,["seat"]=ai.NetId,["current"]=from,["options"]=names};
        if(edit==null)return result;
        int to=edit["choice"]?.GetValue<int>()??-1;
        if(to<0 || to>=pts.Count || to==from || edit["_revote"]?.GetValue<string>()!=voteId ||
           edit["_seat"]?.GetValue<ulong>()!=ai.NetId)return null;
        var next=new MapVote{coord=pts[to].coord,mapGenerationCount=gen};
        voteId=null;
        run.ActionQueueSynchronizer.RequestEnqueue(new VoteForMapCoordAction(ai,source,next));
        return result;
    }
    // Aggregate signals only. No text, identifiers, history or decision changes.
    static void Opening(string kind){
        lock(decisionLock){
            var prev=pending.GetValue(null);
            if(prev==null)return;
            Interlocked.Increment(ref replaced);
            if(Get(prev,"Kind") as string!="combat")return;
            if(kind=="combat")Interlocked.Increment(ref combatOnCombat);
            else Interlocked.Increment(ref otherOnCombat);
        }
    }
    static void Watch(string kind,CancellationToken ct,object __result){
        if(kind=="combat" && __result is System.Threading.Tasks.Task<string> t) _=Observe(t,ct);
    }
    static async System.Threading.Tasks.Task Observe(System.Threading.Tasks.Task<string> t,CancellationToken ct){
        try{
            if(!string.IsNullOrWhiteSpace(await t.ConfigureAwait(false)))return;
            if(ct.IsCancellationRequested)Interlocked.Increment(ref cancelled);
            else Interlocked.Increment(ref empty);
        }catch(OperationCanceledException){Interlocked.Increment(ref cancelled);}
        catch(Exception){Interlocked.Increment(ref faults);}
    }
    static void Plan(object __result){
        try{
            bool end=false;
            foreach(var action in (IEnumerable)__result){
                string type=action.GetType().GetProperty("Type")?.GetValue(action) as string;
                if(type=="play_card"){Interlocked.Increment(ref cardPlans);return;}
                if(type!="end_turn"){end=false;break;}
                end=true;
            }
            if(end){Interlocked.Increment(ref endPlans);return;}
        }catch(Exception){}
        Interlocked.Increment(ref unknownPlans);
    }
    static void CountFallback(){Interlocked.Increment(ref fallback);}
    // The input field's caller ignores the return value. Complete its waiter without
    // adding a "reply" to history, the panel, logs, or the prompt.
    static bool Receive(JsonObject args,ref (bool,string) __result){
        if(!args.ContainsKey("together_read"))return true;
        __result=(false,"stale chat");
        if(args["session"]?.GetValue<string>()!=session)return false;
        int seq=args["together_read"].GetValue<int>();
        lock(chatLock){
            foreach(object e in (IEnumerable)entries.GetValue(null)){
                if((int)Get(e,"Seq")!=seq || (bool)Get(e,"Answered"))continue;
                var tcs=Get(e,"Reply");
                var receipt=Activator.CreateInstance(Mod("Chat.ChatMessage"));
                if(!(bool)tcs.GetType().GetMethod("TrySetResult").Invoke(tcs,new object[]{receipt}))return false;
                e.GetType().GetField("Answered").SetValue(e,true);
                Interlocked.Increment(ref silent);
                __result=(true,"read");
                break;
            }
        }
        return false;
    }
    // Serialise the comparison and upstream consumption on the exact same locks.
    static bool Guard(string decision, ref (bool,string) __result, ref bool __state){
        __state=false;
        var obj=JsonNode.Parse(decision) as JsonObject;
        __result=(false,"stale or unscoped decision");
        if(obj==null || obj["_session"]?.GetValue<string>()!=session)return false;
        chatLock.Enter();
        decisionLock.Enter();
        __state=true;
        object p=pending.GetValue(null);
        if(obj.ContainsKey("_revote")){
            bool clear=p==null;
            foreach(object e in (IEnumerable)entries.GetValue(null))
                if(!(bool)Get(e,"Answered"))clear=false;
            try{
                if(clear && Ballot(obj)!=null){__result=(true,"revote queued");return false;}
            }catch(Exception){ /* reject even on API mismatch */ }
            Interlocked.Increment(ref refused);
            __result=(false,"route no longer available");
            return false;
        }
        bool match=p!=null && (string)Get(p,"Id")==obj["_id"]?.GetValue<string>()
            && (string)Get(p,"Kind")==obj["_kind"]?.GetValue<string>()
            && (ulong)Get(p,"PlayerNetId")==obj["_seat"]?.GetValue<ulong>();
        foreach(object e in (IEnumerable)entries.GetValue(null))
            if(!(bool)Get(e,"Answered"))match=false;
        if(!match)Interlocked.Increment(ref refused);
        return match;
    }
    static void Release(bool __state){
        if(__state){decisionLock.Exit(); chatLock.Exit();}
    }
}
