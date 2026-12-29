import SwiftUI
import Darwin
import AVKit
import UniformTypeIdentifiers

let accent=Color(red:0.29,green:0.333,blue:0.844)
let ink=Color(red:0.106,green:0.13,blue:0.20)
let fog=Color(red:0.952,green:0.961,blue:0.978)
let rule=Color(red:0.877,green:0.899,blue:0.93)
let muted=Color(red:0.36,green:0.40,blue:0.49)
extension String {
    var clean:String{trimmingCharacters(in:.whitespacesAndNewlines)}
}
struct Film:Identifiable {
    let id:String,title:String,path:String,folder:String,batch:String,state:String,channelId:String,copyId:String,styleId:String
    let duration:Double,total:Int,fallback:Int
    init(_ r:JSON){
        channelId=r["channelId"] as? String ?? "ch_default"
        copyId=r["copyId"] as? String ?? "tech"
        styleId=r["styleId"] as? String ?? ""
        id=r["id"] as? String ?? ""
        title=r["title"] as? String ?? ""
        path=r["path"] as? String ?? ""
        folder=r["folder"] as? String ?? ""
        state=r["state"] as? String ?? ""
        batch=r["batch"] as? String ?? ""
        duration=r["duration"] as? Double ?? 0
        total=r["total"] as? Int ?? 0
        fallback=r["fallback"] as? Int ?? 0
    }
    var label:String { state=="approved" ? "已确认" : state=="history" ? "历史成片" : "待审" }
    var durationText:String{String(format:"%02d:%02d",Int(duration)/60,Int(duration)%60)}
    var editable:Bool{state=="awaiting_human"}
    var stats:String{state=="history" ? "仅供回看" : "原生 \(max(0,total-fallback))  ·  替补 \(fallback)"}
}
enum LocalMedia {
    static func file(_ path:String)->URL?{
        let u=WorkspacePath.normalized(path)
        let base=Package.home.path+"/"
        guard !path.isEmpty, u.path.hasPrefix(base), WorkspacePath.resolved(u).path==u.path,
              !u.path.lowercased().contains("/library/application support/hourglass studio/"),
              (try? u.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile)==true else{return nil}
        return u
    }
    static func shots(_ film:Film)->[JSON] {
        guard film.state != "history",let path=file(film.folder+"/clock.json"),
              let data=try? Data(contentsOf:path),let plan=try? JSONSerialization.jsonObject(with:data) as? JSON,
              let rows=plan["shots"] as? [JSON],rows.allSatisfy({row in
                guard let clip=row["clip"] as? String else{return false}
                return clip.hasSuffix(".mp4") && !clip.contains("/") && !clip.contains("..")
              }) else{return []}
        return rows.map { row in
            var item=row
            item["aspect"]=plan["aspect"] as? String ?? "16:9"
            let look=(row["renderedLook"] as? JSON) ?? [:]
            let fallback:JSON?=row["styleId"]==nil ? plan["customTheme"] as? JSON:nil
            let pack=(row["customTheme"] as? JSON) ?? (look["customTheme"] as? JSON) ?? fallback
            item["renderedStyleId"]=(row["styleId"] as? String) ?? (look["styleId"] as? String) ?? (pack?["id"] as? String) ?? film.styleId
            if let name=pack?["name"] as? String {
                item["renderedStyleName"]=name
                item["renderedRevision"]=pack?["revision"] as? Int
            }
            if pack?["schemaVersion"] as? Int==2,let rules=pack?["layout"] as? JSON {
                let key=(item["aspect"] as? String)=="9:16" ? "allowed9x16":"allowed16x9"
                item["layoutChoices"]=rules[key] as? [String]
            }
            let shotVoice=row["voiceSettings"] as? JSON
            let source=shotVoice ?? plan
            let tts=source["tts"] as? String
            item["originalTTS"]=tts=="elevenlabs" ? "eleven":tts
            item["originalVoice"]=source["voice"] as? String
            item["originalVoiceModel"]=source["voiceModel"] as? String ?? "eleven_multilingual_v2"
            item["originalRate"]=shotVoice?["rate"] as? Int ?? plan["voiceRate"] as? Int
            return item
        }
    }
}
final class PlayerShelf {
    private var players=[String:AVPlayer]()
    private var order=[String]()
    func pause(){for p in players.values{p.pause()}}
    func load(_ film:Film)->AVPlayer?{
        pause()
        guard let url=LocalMedia.file(film.path),url.pathExtension.lowercased()=="mp4" else{return nil}
        order.removeAll{$0==url.path};order.append(url.path)
        if let p=players[url.path]{return p}
        if order.count>4 {players.removeValue(forKey:order.removeFirst())}
        let p=AVPlayer(url:url)
        p.actionAtItemEnd = .pause
        players[url.path]=p
        return p
    }
}
struct FilmPlayer:NSViewRepresentable {
    let player:AVPlayer
    func makeNSView(context:Context)->AVPlayerView{
        let v=AVPlayerView()
        v.controlsStyle = .inline
        v.showsFullScreenToggleButton=false
        v.showsSharingServiceButton=false
        v.videoGravity = .resizeAspect
        return v
    }
    func updateNSView(_ v:AVPlayerView,context:Context){if v.player !== player{v.player=player}}
    static func dismantleNSView(_ v:AVPlayerView,coordinator:()){v.player?.pause();v.player=nil}
}
struct DraftShot:Identifiable {
    let id=UUID()
    var line:String
    var track="card"
    var visual=""
}
let sampleTopics="""
光是怎样转弯的？ | 光从空气进入水中，传播方向可能发生变化。这种现象叫折射。把一支铅笔放进水杯，水面处就像出现了一个弯。透镜也利用这个原理来聚焦。
芯片为什么发热？ | 芯片里有大量晶体管。每次开关切换，都会给微小的电容充放电。部分电能转化成热。散热片扩大了接触空气的面积。风扇再把热量带走。
天空为什么是蓝色？ | 太阳光包含许多颜色。空气分子对短波光的散射更强。蓝光因此从各个方向进入眼睛。傍晚时，阳光穿过的空气更多，红色就显得更突出。
光纤怎样传递信号？ | 发射器把电信号变成光信号。光在纤芯里向前传播。包层帮助光留在纤芯内。另一端的探测器再把光信号转回电信号。
"""
final class ChannelModel:ObservableObject {
    let recipes=RecipeStore(root:Package.home)
    let shelf=PlayerShelf()
    let monitor=MonitorModel()
    let canvas=CanvasModel()
    private var diskTopics=""
    @Published var tab=0 {didSet{if tab != 1 {manualPackId=""}}}
    @Published var topics=sampleTopics
    @Published var status=""
    @Published var busy=false
    @Published private(set) var automationSession=""
    @Published private(set) var automationPhase=""
    @Published private(set) var automationComplete=0
    @Published private(set) var stopping=false
    private var automationBatch=""
    private(set) var lastSeenPolls=0
    private var supplyNote=""
    var automating:Bool {!automationSession.isEmpty}
    var autoTarget:Int {
        get {min(20,max(1,recipes.draft.autoTarget ?? 4))}
        set {recipes.strategy{$0.autoTarget=min(20,max(1,newValue))}}
    }
    var autoPullMonitor:Bool {
        get {recipes.draft.autoPullMonitor ?? !monitor.enabled.isEmpty}
        set {recipes.strategy{$0.autoPullMonitor=newValue;if !newValue{$0.cruiseMode=0}}}
    }
    var cruiseMode:Int {
        get {let n=recipes.draft.cruiseMode ?? 0;return autoPullMonitor && [30,60].contains(n) ? n:0}
        set {recipes.strategy{$0.cruiseMode=[30,60].contains(newValue) ? newValue:0;if $0.cruiseMode != 0{$0.autoPullMonitor=true}}}
    }
    @Published var files=[Film]()
    @Published var film:Film?
    @Published var player:AVPlayer?
    @Published var shots=[JSON]()
    @Published var index=0
    @Published var planning=false {didSet{if !planning {manualPackId=""}}}
    @Published var manualPackId=""
    @Published private(set) var manualPacks=[JSON]()
    @Published var draft=[DraftShot]()
    @Published var message=""
    @Published var diagnostic=false
    @Published var runningTitle=""
    @Published var showRecipes=false
    private var watch:DispatchWorkItem?
    private var sequence=0
    private var shelfVersion=0
    @Published var readiness="正在检查本机音画组件"
    @Published var ready=false
    @Published var allowRepeat=false
    @Published var sampleVoice=""
    @Published var sampleChinese=true
    @Published var visualChange=""
    @Published var layoutChange=""
    var shotLayouts:[String] {
        guard shots.indices.contains(index),
              ["card","code"].contains(shots[index]["track"] as? String ?? "") else{return []}
        let shot=shots[index]
        let portrait=shot["aspect"] as? String=="9:16"
        return (shot["layoutChoices"] as? [String] ?? []).filter{
            Self.layoutNames[$0] != nil && !(portrait && $0=="split_left")
        }
    }
    static let layoutNames=["full_stage":"全屏","split_left":"左右分屏","top_bottom":"上下对照","media_overlay":"底图叠层","hero_data":"数字特写"]
    @Published private var editedLine:String?
    var lineChange:String {
        get {editedLine ?? chapter}
        set {editedLine=newValue}
    }
    var canEditLine:Bool {
        shots.indices.contains(index) && ["local","eleven"].contains(shots[index]["originalTTS"] as? String ?? "") &&
        !(shots[index]["originalVoice"] as? String ?? "").isEmpty && shots[index]["originalRate"] as? Int != nil
    }
    @Published var nextWorkspace=""
    private var checkVersion=0
    @Published var reviewing=false
    private var playback:NSObjectProtocol?
    private var opening=true
    private var channelObserver:NSObjectProtocol?
    deinit {if let channelObserver {NotificationCenter.default.removeObserver(channelObserver)}}
    var topicURL:URL {
        Package.home.appendingPathComponent(recipes.channelId=="ch_default" ? "Topics.txt":"Topics-"+recipes.channelId+".txt")
    }
    func reloadChannel(){
        stopReview();shelf.pause();film=nil;player=nil;files=[];shots=[];draft=[];planning=false;index=0
        allowRepeat=false;status="";visualChange="";layoutChange="";editedLine=nil
        topics=LocalMedia.file(topicURL.path).flatMap{try? String(contentsOf:$0,encoding:.utf8)} ?? ""
        diskTopics=topics;monitor.attach(self)
        refresh();checkReady()
    }
    var pool:[JSON]{
        topics.components(separatedBy:.newlines).compactMap{line in
            let a=line.components(separatedBy:"|")
            let name=a[0].clean, brief=a.dropFirst().joined(separator:"|").clean
            return name.isEmpty && brief.isEmpty ? nil : ["title":name,"summary":brief]
        }
    }
    var pending:[Film]{files.filter{$0.editable}}
    var batchFilms:[Film]{guard let film else{return []};return files.filter{$0.batch==film.batch && $0.editable}}
    var chapter:String{guard shots.indices.contains(index) else{return ""};return shots[index]["line"] as? String ?? ""}
    init(){
        channelObserver=NotificationCenter.default.addObserver(forName:Notification.Name("OrynChannelChanged"),object:nil,queue:.main){[weak self] note in
            guard let self, let store=note.object as? RecipeStore,store===self.recipes else{return}
            self.reloadChannel()
        }
        if recipes.channelId != "ch_default"{topics=""}
        if let url=LocalMedia.file(topicURL.path),let t=try? String(contentsOf:url,encoding:.utf8){topics=t}
        diskTopics=topics;monitor.attach(self)
        if LocalMedia.file(Package.home.appendingPathComponent("VidMuse/Production/control/jobs.sqlite3").path) != nil {
            recover()
        }else{refresh()}
        checkReady()
    }
    func recover(){
        Portal.submit(["op":"recover"]){r in
            if let info=r["value"] as? JSON, let n=info["failed"] as? Int,n>0 {
                self.status="中断的 "+String(n)+" 条已标记失败，已完成成片保留"
            }else if let err=r["error"] as? String,r["kind"] as? String != "Busy" {self.message=err}
            self.refresh()
        }
    }
    func checkReady(){
        checkVersion+=1
        let n=checkVersion, settings=recipes.draft
        sampleVoice="";ready=false
        let known=settings.tts=="eleven" && Direct.hasElevenCredential()
        Portal.submit(["op":"readiness","voice":settings.voice,"tts":settings.tts,"hasElevenKey":known]){r in
            guard n==self.checkVersion else{return}
            let v=r["value"] as? JSON
            self.ready=v?["ready"] as? Bool==true
            self.sampleVoice=v?["sampleVoice"] as? String ?? ""
            self.sampleChinese=v?["sampleChinese"] as? Bool ?? true
            self.readiness=v?["message"] as? String ?? r["error"] as? String ?? "请检查本机组件"
        }
    }
    func workspaceSelection(_ reset:Bool){
        guard !busy,Package.env["ORYN_WORKSPACE"]==nil else{return}
        if reset{
            UserDefaults.standard.removeObject(forKey:Package.selection)
            nextWorkspace="下次打开使用预览工作区"
            return
        }
        let picker=NSOpenPanel()
        picker.canChooseFiles=false;picker.canChooseDirectories=true;picker.allowsMultipleSelection=false
        picker.message="仅选择已完成迁移的独立副本，重新打开应用后生效。"
        guard picker.runModal() == .OK,let u=picker.url else{return}
        guard Package.validMigrated(u.path) else{nextWorkspace="请选择已迁移成功的独立工作区。";return}
        UserDefaults.standard.set(Package.normalized(u.path).path,forKey:Package.selection)
        nextWorkspace="下次打开使用 "+u.path
    }
    // Keep new subscription lines even when a user edits a topic while a fetch finishes.
    // Lock only the read/merge/replace of this small local file, never the network call.
    func mergeMonitor(){storeTopics(quiet:automating)}
    @discardableResult func storeTopics(quiet:Bool=false)->Bool {
        do{
            let dir=Package.home.appendingPathComponent("Monitor",isDirectory:true)
            guard WorkspacePath.resolved(dir).path==dir.path,WorkspacePath.resolved(topicURL).path==topicURL.path,
                  topicURL.deletingLastPathComponent().path==Package.home.path else{throw CocoaError(.fileWriteNoPermission)}
            try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            let lock=Darwin.open(dir.appendingPathComponent(".pool.lock").path,O_CREAT|O_RDWR|O_NOFOLLOW,0o600)
            guard lock>=0 else{throw CocoaError(.fileWriteNoPermission)}
            defer{Darwin.close(lock)}
            guard flock(lock,LOCK_EX)==0 else{throw CocoaError(.fileWriteNoPermission)}
            let old=try LocalMedia.file(topicURL.path).map{try String(contentsOf:$0,encoding:.utf8)} ?? ""
            var next=topics
            if old != diskTopics {
                let seen=Set((next+"\n"+diskTopics).components(separatedBy:.newlines).map{$0.clean})
                let added=old.components(separatedBy:.newlines).filter{!$0.clean.isEmpty && !seen.contains($0.clean)}
                if !added.isEmpty {
                    if next==sampleTopics && !old.hasPrefix(sampleTopics){next=""}
                    next+=(!next.isEmpty && !next.hasSuffix("\n") ? "\n":"")+added.joined(separator:"\n")
                }
            }
            if next != old {try next.write(to:topicURL,atomically:true,encoding:.utf8)}
            diskTopics=next
            if topics != next {topics=next}
            return true
        }catch{
            let info="保存选题失败，请检查工作区。"
            if quiet || automating {status=info}else{message=info}
            return false
        }
    }
    func addSource(){
        let picker=NSOpenPanel()
        picker.allowedContentTypes=[.json,.plainText]
        guard picker.runModal() == .OK,let url=picker.url else{return}
        importSource(url)
    }
    func importSource(_ url:URL){
        guard !WorkspacePath.resolved(url).path.lowercased().contains("/library/application support/hourglass studio/") else{return}
        do{
            let data=try Data(contentsOf:url)
            if url.pathExtension.lowercased()=="json" {
                let obj=try JSONSerialization.jsonObject(with:data)
                let rows=(obj as? [JSON]) ?? (obj as? JSON)?["items"] as? [JSON] ?? []
                // Only the separator between records may start a new pool item.
                func singleLine(_ field:String?)->String{
                    (field ?? "").components(separatedBy:.newlines)
                        .map(\.clean).filter{!$0.isEmpty}.joined(separator:" ")
                }
                let names=rows.compactMap{r->String? in
                    let title=singleLine(r["title"] as? String)
                    let body=singleLine(r["description"] as? String ?? r["spokenText"] as? String ?? r["summary"] as? String)
                    if title.isEmpty && body.isEmpty{return nil}
                    return title+" | "+body
                }
                if names.isEmpty{throw CocoaError(.fileReadCorruptFile)}
                topics=names.joined(separator:"\n")
            }else{
                guard let t=String(data:data,encoding:.utf8),!t.clean.isEmpty else{throw CocoaError(.fileReadCorruptFile)}
                topics=t
            }
            storeTopics()
        }catch{message="选题格式无法读取，请选择 UTF-8 文本或监控 JSON。"}
    }
    func stopReview(){
        if let playback {NotificationCenter.default.removeObserver(playback)}
        playback=nil;reviewing=false;shelf.pause()
    }
    func playBatch(){
        if reviewing {stopReview();return}
        let rows=batchFilms
        guard !rows.isEmpty else{return}
        func advance(_ index:Int){
            if index>=rows.count{stopReview();status="已连续预览本批 \(rows.count) 条，等待确认";return}
            select(rows[index])
            guard let p=player,let item=p.currentItem else{return}
            reviewing=true
            playback=NotificationCenter.default.addObserver(forName:AVPlayerItem.didPlayToEndTimeNotification,object:item,queue:.main){[weak self] _ in
                guard let self,self.reviewing else{return}
                advance(index+1)
            }
            p.seek(to:.zero);p.play()
        }
        advance(0)
    }
    func select(_ next:Film,shot:Int=0,quiet:Bool=false){
        stopReview()
        let begin=ProcessInfo.processInfo.systemUptime
        shelfVersion+=1
        let tag=shelfVersion
        planning=false
        visualChange="";layoutChange="";editedLine=nil;index=shot;film=next
        player=shelf.load(next)
        if player==nil && !quiet && !automating {message="找不到工作区中的成片。"}
        shots=[]
        DispatchQueue.global(qos:.userInitiated).async {
            let rows=LocalMedia.shots(next)
            DispatchQueue.main.async{
                guard tag==self.shelfVersion else{return}
                self.shots=rows
                if !rows.indices.contains(self.index){self.index=0}
                if self.index>0{self.seek(self.index)}
                if Package.env["ORYN_WORKSPACE"] != nil {
                    print("OPEN_MS",Int((ProcessInfo.processInfo.systemUptime-begin)*1000),"shots",rows.count);fflush(stdout)
                }
            }
        }
    }
    func navigate(_ step:Int){
        if step != 2{stopReview()}
        tab=step
        if step==1 && film==nil && draft.isEmpty {newPlan()}
        if step==2 {planning=false}
    }
    func seek(_ i:Int){
        guard shots.indices.contains(i) else{return}
        stopReview()
        if i != index{visualChange="";layoutChange="";editedLine=nil}
        index=i
        player?.pause()
        player?.seek(to:CMTime(value:Int64(shots[i]["start"] as? Int ?? 0),timescale:60),toleranceBefore:.zero,toleranceAfter:.zero)
    }
    func loadManualPacks(){
        Portal.submit(["op":"styleClone","action":"list"]){[weak self] reply in
            guard let self,self.planning,self.tab==1 else{return}
            guard let list=reply["value"] as? [JSON] else{
                self.message=reply["error"] as? String ?? "读取共享创作包失败。";return
            }
            self.manualPacks=list.filter{$0["schemaVersion"] as? Int==2}
        }
    }
    func newPlan(){
        manualPackId=""
        let top=pool.first ?? [:]
        var lines=[String](), sentence=""
        for ch in top["summary"] as? String ?? "" {
            sentence.append(ch)
            if "。！？!?".contains(ch) && !sentence.clean.isEmpty{
                lines.append(sentence.clean);sentence=""
            }
        }
        if !sentence.clean.isEmpty{lines.append(sentence.clean)}
        if lines.isEmpty{lines=[top["title"] as? String ?? ""]}
        draft=lines.map{DraftShot(line:$0)}
        planning=true;tab=1;shelf.pause()
    }
    func refresh(prefer:String="",go:Bool=false,quiet:Bool=false){
        sequence+=1
        let n=sequence
        Portal.submit(["op":"list"]){r in
            guard n==self.sequence else{return}
            if let err=r["error"] as? String{
                if !quiet && !self.automating {self.message=err}
                return
            }
            let all=(r["value"] as? [JSON] ?? []).map(Film.init).filter{$0.channelId==self.recipes.channelId}
            var groups=[String](), bucket=[String:[Film]]()
            for f in all where !f.path.isEmpty && ["approved","history","awaiting_human"].contains(f.state) {
                if bucket[f.batch]==nil {groups.append(f.batch)}
                bucket[f.batch,default:[]].append(f)
            }
            let list=groups.flatMap{key-> [Film] in
                var rows=Array((bucket[key] ?? []).reversed())
                if key.count==32,let path=LocalMedia.file(Package.home.appendingPathComponent("batch-"+key+".json").path),
                   let data=try? Data(contentsOf:path),let b=try? JSONSerialization.jsonObject(with:data) as? JSON,
                   let ordered=b["films"] as? [JSON]{
                    let keys=ordered.compactMap{$0["id"] as? String}
                    rows.sort{(keys.firstIndex(of:$0.id) ?? Int.max)<(keys.firstIndex(of:$1.id) ?? Int.max)}
                    if self.status.isEmpty,let info=b["summary"] as? String{self.status=info}
                }
                return rows
            }
            self.files=list
            let id=prefer.isEmpty ? self.film?.id:prefer
            if let next=list.first(where:{$0.id==id}) ?? self.pending.first ?? list.first {
                if self.film?.path != next.path || self.film?.state != next.state {self.select(next,shot:self.film?.id==next.id ? self.index:0,quiet:quiet)}
            }
            if self.tab != 3 && (go || (self.opening && !self.pending.isEmpty)){self.navigate(2)}
            self.opening=false
        }
    }
    static func manual(_ pool:[JSON],_ draft:[DraftShot],recipe:inout JSON)->[JSON]{
        let records=draft.filter{!$0.line.clean.isEmpty}.map{["line":$0.line.clean,"title":String($0.line.clean.prefix(12)),"visual":$0.visual,"track":$0.track]}
        guard let first=records.first else{return []}
        let name=(pool.first?["title"] as? String ?? "").clean
        let title=name.isEmpty ? String((first["line"] ?? "手动分镜").prefix(24)):name
        if (recipe["motionEngine"] as? String ?? "").isEmpty,let writer=recipe["engine"] as? String,writer != "local" {
            recipe["motionEngine"]=writer
            recipe["motionModel"]=recipe["model"] as? String ?? ""
        }
        recipe["engine"]="local"
        return [["title":title,"shots":records]]
    }
    func productionRecipe(planned:Bool)->JSON? {
        var recipe=recipes.recipe
        guard planned,!manualPackId.isEmpty else{return recipe}
        guard let pack=recipes.readStyle(manualPackId),pack["schemaVersion"] as? Int==2 else{return nil}
        // This override never carries channel, model, track permission or credential choices.
        recipe["styleId"]=manualPackId
        recipe["customTheme"]=pack
        recipe["world"]=pack["baseWorld"]
        return recipe
    }
    func start(_ planned:Bool=false,one:Bool=false){
        guard !busy else{return}
        let automatic = !planned && !one
        func fail(_ info:String){
            if automatic {status="自动化未启动 · "+info}else{message=info}
        }
        guard storeTopics(quiet:automatic) else{return}
        if let issue=recipes.validation{fail(issue);return}
        if recipes.dirty && !recipes.save(){fail("请先检查频道配方。");return}
        guard var recipe=productionRecipe(planned:planned) else{
            fail("找不到本次选用的创作包，请重新选择。");loadManualPacks();return
        }
        if recipes.draft.tts=="local" {
            guard !sampleVoice.isEmpty else{fail("请等待本机音色检查完成或安装系统音色。");checkReady();return}
            recipe["voice"]=sampleVoice
        }
        let inputs=planned ? Self.manual(pool,draft,recipe:&recipe):pool
        let pull=automatic && autoPullMonitor && !monitor.enabled.isEmpty
        guard !inputs.isEmpty || pull else{fail("请添加选题或填写分镜台词。");return}
        let writing=recipes.draft.engine != "local"
        let motion=planned ? draft.contains{$0.track=="code"}:writing || recipes.draft.motionEngine=="api"
        let avatar=planned ? draft.contains{$0.track=="avatar"}:!recipes.draft.presenter.isEmpty &&
            (writing || recipes.template.blocks.contains{$0.enabled && $0.preferredTrack=="avatar"})
        // This entry point is a user gesture. Resolve the session's credentials
        // here, before handing it off to the unattended worker.
        var monitorKey:String?
        supplyNote=""
        do{
            recipe=try Direct.prepared(recipe,includeWriting:!planned,includeMotion:motion,voice:true,avatar:avatar,interactive:true)
            // Include sources still cooling down when a later cruise cycle may need them.
            if pull && (cruiseMode>0 ? monitor.enabled.contains(where:{$0["provider"] as? String=="tikhub"}) : monitor.needsKey(force:false)){
                monitorKey=try Direct.monitorKey(interactive:true)
                if monitorKey==nil {
                    guard !inputs.isEmpty || monitor.enabled.contains(where:{$0["provider"] as? String=="free_rss"}) else{
                        throw Direct.Failure(info:"请先在设置中保存 TikHub 密钥。")
                    }
                    supplyNote=" · 未配置 TikHub 密钥，本轮跳过付费订阅"
                }
            }
        }catch{
            fail(error.localizedDescription)
            message=error.localizedDescription
            return
        }
        let repeatOnce=planned || allowRepeat
        if !planned{allowRepeat=false}else{manualPackId=""}
        if automatic {automate(inputs,recipe,pull:pull,repeatOnce:repeatOnce,monitorKey:monitorKey)}
        else {produce(inputs,recipe,1,repeatOnce:repeatOnce)}
    }
    private func automate(_ inputs:[JSON],_ recipe:JSON,pull:Bool,repeatOnce:Bool,monitorKey:String?){
        let session=UUID().uuidString
        let target=autoTarget
        var q:JSON=["op":"automate","topics":inputs,"recipe":recipe,"allowRepeat":repeatOnce,
                    "autoTarget":target,"autoPullMonitor":pull,"cruiseMode":pull ? cruiseMode:0,"sessionId":session]
        q["_tikhubKey"]=monitorKey
        lastSeenPolls=0
        stopReview()
        opening=false;busy=true;stopping=false;automationComplete=0;automationBatch=""
        automationSession=session;automationPhase=pull ? "polling":"producing"
        status=supplyNote;runningTitle="自动化生产中 · 已完成 0/\(target) 条"
        observeAutomation(session)
        Portal.submit(q){[weak self] response in
            guard let self,self.automationSession==session else{return}
            self.watch?.cancel();self.watch=nil
            if let report=response["value"] as? JSON {
                let films=report["films"] as? [JSON] ?? []
                let reason=report["reason"] as? String ?? "本轮结束"
                let summary=report["summary"] as? String ?? "已完成 \(films.count)/\(target) 条 · "+reason
                self.finishAutomation(summary,films:films)
            }else{
                let reason=self.stopping ? "手动停止":response["error"] as? String ?? "制作已中断"
                self.stopping=true
                self.runningTitle="自动化已停止 · 正在核对本轮成片"
                // Recovery runs only after the prior process released its workspace.
                // Count committed movies even when interruption preceded a status write.
                Portal.submit(["op":"recover"]){[weak self] _ in
                    guard let self,self.automationSession==session else{return}
                    self.readAutomation()
                    Portal.submit(["op":"list"]){[weak self] result in
                        guard let self,self.automationSession==session else{return}
                        let films=(result["value"] as? [JSON] ?? []).filter {
                            !self.automationBatch.isEmpty && $0["batch"] as? String==self.automationBatch &&
                                $0["state"] as? String=="awaiting_human"
                        }
                        let count=max(films.count,self.automationComplete)
                        self.finishAutomation("自动化已停止 · 已完成 \(count)/\(target) 条 · "+reason,films:films)
                    }
                }
            }
        }
    }
    private func finishAutomation(_ summary:String,films:[JSON]){
        let merged=storeTopics(quiet:true)
        status=summary+supplyNote+(merged ? "":" · 选题池同步失败")
        supplyNote=""
        automationComplete=max(automationComplete,films.count)
        automationPhase="done";automationSession="";stopping=false
        runningTitle="";busy=false
        monitor.refresh()
        refresh(prefer:films.first?["id"] as? String ?? "",go:!films.isEmpty,quiet:true)
    }
    func stopProduction(){
        guard busy,!stopping else{return}
        if automating {
            stopping=true
            runningTitle="正在停止自动化生产 · 已完成 \(automationComplete)/\(autoTarget) 条"
        }
        Portal.stop()
    }
    private func observeAutomation(_ session:String){
        let next=DispatchWorkItem{[weak self] in
            guard let self,self.automationSession==session,!self.stopping else{return}
            self.readAutomation()
            self.observeAutomation(session)
        }
        watch=next
        DispatchQueue.main.asyncAfter(deadline:.now()+(automationPhase=="waiting" ? 4:1),execute:next)
    }
    private func readAutomation(){
        guard let path=LocalMedia.file(Package.home.appendingPathComponent("automation.json").path),
              let size=try? path.resourceValues(forKeys:[.fileSizeKey]).fileSize,size<64*1024,
              let data=try? Data(contentsOf:path),let row=try? JSONSerialization.jsonObject(with:data) as? JSON else{return}
        updateAutomation(row)
    }
    func updateAutomation(_ row:JSON){
        guard automating,row["sessionId"] as? String==automationSession,
              let phase=row["phase"] as? String else{return}
        automationPhase=phase
        automationBatch=row["batch"] as? String ?? automationBatch
        let complete=row["complete"] as? Int ?? 0
        let target=row["target"] as? Int ?? autoTarget
        let title=row["title"] as? String ?? ""
        let progress="已完成 \(complete)/\(target) 条"
        let changed=complete>automationComplete
        automationComplete=complete
        guard !stopping else{return}
        switch phase {
        case "waiting":
            let next=row["nextPollAt"] as? Double ?? 0
            let minutes=Int(min(60,max(0,ceil((next-Date().timeIntervalSince1970)/60))))
            let wait=minutes>0 ? "\(minutes) 分钟后巡检监控新题":"即将巡检监控新题"
            runningTitle="自动化待命 · "+wait+" · "+progress
        case "polling":runningTitle="自动化生产中 · 正在巡检监控源 · "+progress
        case "done":runningTitle=row["summary"] as? String ?? progress
        default:runningTitle="自动化生产中 · "+progress+(title.isEmpty ? "":" · "+title)
        }
        if changed {refresh(quiet:true)}
        // A short poll can start and finish between two four-second samples,
        // even when both snapshots show "waiting".
        if let polls=row["polls"] as? Int,polls>lastSeenPolls {
            lastSeenPolls=polls
            mergeMonitor()
            monitor.refresh()
        }
    }
    func sample(){
        guard !busy,!sampleVoice.isEmpty else{checkReady();return}
        let topic:JSON=sampleChinese ? ["title":"光为什么在水面转弯？","summary":"一束光从水里斜射出来，进入空气。光线偏离了垂直于水面的法线。这种现象叫折射。"] : ["title":"How does light bend?","summary":"A ray of light bends as it leaves water and enters air. This is called refraction."]
        produce([topic],["channelId":recipes.channelId,"engine":"local","world":"apple_white_lab","tts":"local","voice":sampleVoice,"rate":215,"aspect":recipes.draft.aspect ?? "16:9"],1,repeatOnce:true)
    }
    func produce(_ inputs:[JSON], _ recipe:JSON, _ count:Int,repeatOnce:Bool=false){
        busy=true;status="正在制作";runningTitle="正在准备配音和画面"
        stopReview()
        observe()
        Portal.submit(["op":"batch","count":count,"topics":inputs,"recipe":recipe,"allowRepeat":repeatOnce]){r in
            self.watch?.cancel();self.watch=nil;self.runningTitle="";self.busy=false
            guard let report=r["value"] as? JSON else{self.status=r["error"] as? String ?? "制作已停止";self.recover();return}
            self.status=report["summary"] as? String ?? "制作结束"
            let list=report["films"] as? [JSON] ?? []
            if list.isEmpty{self.message=self.status}
            self.refresh(prefer:list.first?["id"] as? String ?? "",go:!list.isEmpty)
        }
    }
    func observe(){
        let item=DispatchWorkItem{ [weak self] in
            guard let self,self.busy else{return}
            Portal.submit(["op":"list"]){r in
                guard self.busy else{return}
                if let all=r["value"] as? [JSON],let row=all.first,let key=row["batch"] as? String{
                    let done=all.filter{($0["batch"] as? String)==key && $0["state"] as? String=="awaiting_human"}.count
                    if let title=row["title"] as? String {self.runningTitle="已保存 \(done) 条   ·   "+title}
                }
                self.observe()
            }
        }
        watch=item
        DispatchQueue.main.asyncAfter(deadline:.now()+2,execute:item)
    }
    func redo(_ i:Int,_ track:String?=nil){
        guard let film,film.editable,!busy,shots.indices.contains(i) else{return}
        var q:JSON=["op":"redo","id":film.id,"index":i,"recipe":recipes.recipe,"expectedPath":film.path]
        if let track{q["track"]=track}
        if let issue=recipes.validation{message=issue;return}
        if index==i && !visualChange.clean.isEmpty{q["visual"]=visualChange.clean}
        let kind=track ?? shots[i]["track"] as? String ?? "card"
        if index==i,["card","code"].contains(kind),shotLayouts.contains(layoutChange) {q["layoutMode"]=layoutChange}
        let changed=index==i && lineChange.clean != chapter.clean
        var recipe=recipes.recipe
        if changed {
            guard canEditLine else{message="原片缺少配音记录，请保留原声。";return}
            guard !lineChange.clean.isEmpty else{message="请填写本镜台词。";return}
            q["line"]=lineChange.clean
            recipe["tts"]=shots[i]["originalTTS"]
            recipe["voice"]=shots[i]["originalVoice"]
            recipe["voiceModel"]=shots[i]["originalVoiceModel"]
            recipe["rate"]=shots[i]["originalRate"]
        }
        let needsNewCode=kind=="code" && ((shots[i]["track"] as? String) != "code" || q["visual"] != nil)
        do{q["recipe"]=try Direct.prepared(recipe,includeWriting:false,includeMotion:needsNewCode,voice:changed,avatar:kind=="avatar",
                                  hasAvatarImage:shots[i]["avatarAsset"] as? String != nil || shots[i]["presenterRef"] as? String != nil)}
        catch{message=error.localizedDescription;return}
        if index != i{visualChange="";layoutChange="";editedLine=nil}
        stopReview()
        self.index=i
        player?.pause()
        busy=true;runningTitle="正在更新第 \(i+1) 镜"
        Portal.submit(q){r in
            self.busy=false;self.runningTitle=""
            guard let row=r["value"] as? JSON else{self.message=r["error"] as? String ?? "本次没有修改原片";return}
            self.status=changed ? "第 \(i+1) 镜台词与配音已更新，保留其他镜头":"第 \(i+1) 镜已更新，保留其余镜头与原声"
            self.select(Film(row),shot:i)
            self.refresh(prefer:film.id)
        }
    }
    func approve(_ all:Bool){
        guard let film,film.editable,!busy else{return}
        let rows=all ? batchFilms:[film]
        stopReview()
        busy=true;runningTitle="正在确认成片"
        Portal.submit(["op":"approve","ids":rows.map{$0.id},"expectedPaths":Dictionary(uniqueKeysWithValues:rows.map{($0.id,$0.path)})]){r in
            self.busy=false;self.runningTitle=""
            if let e=r["error"] as? String{self.message=e}
            else{self.status="已确认 \(rows.count) 条成片，保存在本机"}
            self.refresh()
        }
    }
    func draftDirectory(){
        guard let film,film.state != "history",!busy else{return}
        let picker=NSOpenPanel()
        picker.canChooseDirectories=true;picker.canChooseFiles=false
        picker.canCreateDirectories=true;picker.allowsMultipleSelection=false
        picker.prompt="导出剪映草稿"
        picker.message="请选择保存草稿的文件夹。将新建一个独立草稿，包含原始分镜、配音和字幕。"
        guard picker.runModal() == .OK,let dir=picker.url else{return}
        exportDraft(film,dir)
    }
    func exportDraft(_ film:Film,_ dir:URL){
        guard !busy,film.state != "history" else{return}
        let path=WorkspacePath.resolved(dir).path
        guard Self.external(dir,root:Package.home) else{message="请选择独立导出目录。";return}
        stopReview()
        busy=true;runningTitle="正在打包分镜、配音和字幕"
        Portal.submit(["op":"jianying","directory":path,"id":film.id,"expectedPath":film.path]){r in
            self.busy=false;self.runningTitle=""
            guard let v=r["value"] as? JSON,let output=v["path"] as? String else{self.message=r["error"] as? String ?? "草稿导出失败";return}
            self.status="剪映草稿已导出到 "+output
        }
    }
    func relinkDraft(){
        guard !busy else{return}
        let panel=NSOpenPanel()
        panel.canChooseFiles=false;panel.canChooseDirectories=true;panel.allowsMultipleSelection=false
        panel.message="请选择 Oryn 导出后整体移动、尚未修改的草稿目录。只更新该草稿内的素材路径。"
        panel.prompt="重新关联"
        guard panel.runModal() == .OK,let path=panel.url?.path else{return}
        guard Self.external(URL(fileURLWithPath:path),root:Package.home) else{message="请选择独立导出目录。";return}
        diagnostic=false
        busy=true;runningTitle="正在核对草稿素材"
        Portal.submit(["op":"relink","directory":path]){r in
            self.busy=false;self.runningTitle=""
            if r["value"] != nil {self.status="草稿素材已重新关联"}
            else{self.message=r["error"] as? String ?? "无法重新关联，请核对草稿"}
        }
    }
    static func external(_ url:URL,root:URL)->Bool{
        func canonical(_ u:URL)->String{
            (WorkspacePath.resolved(u).path+"/").precomposedStringWithCanonicalMapping.lowercased()
        }
        let dest=canonical(url)
        guard !dest.hasPrefix(canonical(root)),!dest.contains("/library/application support/hourglass studio/") else{return false}
        var parent=WorkspacePath.resolved(url)
        while parent.path != "/" && !parent.path.isEmpty{
            if FileManager.default.fileExists(atPath:parent.appendingPathComponent("VidMuse/Production/control/jobs.sqlite3").path){return false}
            parent=parent.deletingLastPathComponent()
        }
        return true
    }
    static func copyMovie(from src:URL,to target:URL,root:URL,commit:((URL,URL)throws->Void)?=nil)throws{
        let fm=FileManager.default
        let parent=WorkspacePath.resolved(target.deletingLastPathComponent())
        let dst=parent.appendingPathComponent(target.lastPathComponent)
        guard dst.pathExtension.lowercased()=="mp4",external(parent,root:root),external(dst,root:root),
              dst.path != WorkspacePath.resolved(src).path else{throw CocoaError(.fileWriteNoPermission)}
        if let attr=try? fm.attributesOfItem(atPath:dst.path) {
            guard attr[.type] as? FileAttributeType == .typeRegular,(attr[.referenceCount] as? Int)==1 else{throw CocoaError(.fileWriteNoPermission)}
        }
        let tmp=parent.appendingPathComponent(UUID().uuidString+".tmp")
        defer{try? fm.removeItem(at:tmp)}
        try fm.copyItem(at:src,to:tmp)
        if let commit{try commit(tmp,dst)}
        else if Darwin.rename(tmp.path,dst.path) != 0 {throw CocoaError(.fileWriteUnknown)}
    }
    func exportMovie(){
        guard let film,let src=LocalMedia.file(film.path) else{return}
        let p=NSSavePanel()
        p.allowedContentTypes=[.mpeg4Movie]
        p.nameFieldStringValue=String(film.title.prefix(80)).replacingOccurrences(of:"/",with:"-")+".mp4"
        guard p.runModal() == .OK,let url=p.url else{return}
        do{
            try Self.copyMovie(from:src,to:url,root:Package.home)
            status="成片已导出到 "+url.lastPathComponent
        }catch{message="请选择工作区外的独立文件，并检查空间和写入权限。"}
    }
}
