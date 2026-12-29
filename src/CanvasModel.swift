import SwiftUI
import AVKit
import UniformTypeIdentifiers

enum CanvasPort:String,CaseIterable {
    case image, script, video, audio
    var label:String {
        switch self {case .image:return "图像";case .script:return "分镜";case .video:return "视频";case .audio:return "配音"}
    }
    var tint:Color {
        switch self {case .image:return Color(red:0.54,green:0.35,blue:0.82)
        case .script:return Color(red:0.82,green:0.48,blue:0.1)
        case .video:return Color(red:0.19,green:0.43,blue:0.82)
        case .audio:return Color(red:0,green:0.57,blue:0.48)}
    }
}
enum CanvasKind:String,CaseIterable {
    case character,script="script_shot",image="vidmuse_image",video="vidmuse_video",stage="local_stage",avatar,sequence="sequence_out"
    var name:String {
        switch self {case .character:return "角色参考";case .script:return "分镜脚本";case .image:return "生图"
        case .video:return "视频";case .stage:return "配音与白棚";case .avatar:return "数字人";case .sequence:return "成片合成"}
    }
    var icon:String {
        switch self {case .character:return "person.crop.square";case .script:return "text.alignleft"
        case .image:return "photo";case .video:return "video";case .stage:return "waveform"
        case .avatar:return "person.wave.2";case .sequence:return "film.stack"}
    }
    var inputs:[CanvasPort] {
        switch self {case .character:return [.image];case .script:return [];case .image,.video:return [.image,.script]
        case .stage:return [.script];case .avatar:return [.image,.script,.audio];case .sequence:return [.video,.audio]}
    }
    var outputs:[CanvasPort] {
        switch self {case .character,.image:return [.image];case .script:return [.script];case .video:return [.video]
        case .stage,.avatar:return [.video,.audio];case .sequence:return []}
    }
    func accepts(_ source:CanvasKind,_ port:CanvasPort)->Bool {
        inputs.contains(port) && source.outputs.contains(port) &&
          (self != .avatar || port != .audio || source == .stage)
    }
    func capacity(_ port:CanvasPort)->Int {
        if self == .sequence {return 240}
        if port == .image && (self == .image || self == .video){return 4}
        return 1
    }
    var tint:Color {(outputs.first?.tint) ?? accent}
}

struct CanvasEdge:Identifiable,Equatable {
    let from:String,to:String,port:CanvasPort
    var id:String {from+":"+to+":"+port.rawValue}
    var data:JSON {["from":from,"to":to,"port":port.rawValue]}
}
struct CanvasSocket:Equatable {
    let node:String, port:CanvasPort
}
struct CanvasNode:Identifiable {
    static let width:CGFloat=214,height:CGFloat=160
    var data:JSON
    let id:String,kind:CanvasKind
    init?(_ data:JSON) {
        guard let key=data["id"] as? String,!key.isEmpty,let type=CanvasKind(rawValue:data["kind"] as? String ?? "") else{return nil}
        self.data=data;id=key;kind=type
    }
    func text(_ key:String)->String {data[key] as? String ?? ""}
    func number(_ key:String,_ fallback:Double=0)->Double {(data[key] as? NSNumber)?.doubleValue ?? fallback}
    var name:String {text("name").clean.isEmpty ? kind.name:text("name")}
    var title:String {
        switch kind {
        case .character:return text("anchor")
        case .script,.stage,.avatar:return text("line").isEmpty ? text("prompt"):text("line")
        default:return text("prompt")
        }
    }
    var state:String {text("state")}
    var origin:CGPoint {CGPoint(x:number("x"),y:number("y"))}
    var center:CGPoint {CGPoint(x:origin.x+Self.width/2,y:origin.y+Self.height/2)}
    func port(_ p:CanvasPort,out:Bool)->CGPoint {
        let ports=out ? kind.outputs:kind.inputs
        let offset=(CGFloat(ports.firstIndex(of:p) ?? 0)-CGFloat(ports.count-1)/2)*44
        return CGPoint(x:origin.x+(out ? Self.width:0),y:center.y+offset)
    }
}

final class CanvasModel:ObservableObject {
    @Published private(set) var boards=[JSON]()
    @Published private(set) var availablePacks=[JSON]()
    @Published var overridePack=""
    @Published private(set) var boardId=""
    @Published private(set) var name=""
    @Published private(set) var nodes=[CanvasNode]()
    @Published private(set) var edges=[CanvasEdge]()
    @Published private(set) var selected=""
    @Published private(set) var zoom:CGFloat=1
    @Published private(set) var pan=CGPoint(x:28,y:24)
    @Published private(set) var busy=false
    @Published private(set) var saving=false
    @Published private(set) var dirty=false
    @Published private(set) var running=""
    @Published private(set) var cancelling=false
    @Published var note=""
    @Published var socket:CanvasSocket?
    @Published var pointer:CGPoint?
    @Published var confirmRemoval=false
    @Published var viewing=false
    private(set) var movie:AVPlayer?
    private(set) var image:NSImage?
    private(set) weak var channel:ChannelModel?
    private var board:JSON=[:]
    private var version=0
    private var previewVersion=0
    private var nextSave:DispatchWorkItem?
    private var afterSave:(()->Void)?
    private var timer:Timer?
    var viewport=CGSize(width:840,height:510)
    private var dragAnchor:CGPoint?
    private var panAnchor:CGPoint?
    private var scaleAnchor:CGFloat?
    private var thumbs=NSCache<NSString,NSImage>()
    var current:CanvasNode? {nodes.first{$0.id==selected}}
    var readyCount:Int {nodes.filter{$0.state=="ready"}.count}
    var isRunning:Bool {!running.isEmpty}
    deinit {timer?.invalidate()}
    init(){thumbs.countLimit=100}

    private func decode(_ value:JSON)->([CanvasNode],[CanvasEdge])? {
        let raw=value["nodes"] as? [JSON] ?? []
        let rows=raw.compactMap(CanvasNode.init)
        let keys=Set(rows.map(\.id))
        guard rows.count==raw.count,keys.count==rows.count else{return nil}
        var links=[CanvasEdge]()
        for e in value["edges"] as? [JSON] ?? [] {
            guard let a=e["from"] as? String,let b=e["to"] as? String,
                  keys.contains(a),keys.contains(b),let p=CanvasPort(rawValue:e["port"] as? String ?? "") else{return nil}
            links.append(CanvasEdge(from:a,to:b,port:p))
        }
        return (rows,links)
    }
    private func adopt(_ value:JSON)->Bool {
        guard let key=value["id"] as? String,!key.isEmpty,let (rows,links)=decode(value) else{
            note="画布数据无法读取，原文件已保留。";return false
        }
        if boardId != key {overridePack=""}
        board=value;boardId=key;name=value["name"] as? String ?? ""
        nodes=rows;edges=links
        zoom=(value["zoom"] as? NSNumber)?.doubleValue ?? 1
        pan=CGPoint(x:(value["panX"] as? NSNumber)?.doubleValue ?? 28,y:(value["panY"] as? NSNumber)?.doubleValue ?? 24)
        dirty=false
        if let i=boards.firstIndex(where:{$0["id"] as? String==key}) {boards[i]["name"]=name}
        else {boards.append(["id":key,"name":name])}
        if current==nil {selected=rows.first?.id ?? ""}
        return true
    }
    private var snapshot:JSON {
        var value=board
        value["nodes"]=nodes.map(\.data);value["edges"]=edges.map(\.data)
        value["name"]=name.clean.isEmpty ? "未命名画布":name.clean
        value["zoom"]=Double(zoom);value["panX"]=Double(pan.x);value["panY"]=Double(pan.y)
        return value
    }
    private func changed(){
        version+=1;dirty=true
        nextSave?.cancel()
        let task=DispatchWorkItem{[weak self] in self?.flush()}
        nextSave=task
        DispatchQueue.main.asyncAfter(deadline:.now()+0.45,execute:task)
    }
    func flush(){
        nextSave?.cancel();nextSave=nil
        guard !saving else{return}
        guard dirty,!boardId.isEmpty else{
            let go=afterSave;afterSave=nil;go?()
            return
        }
        let token=version
        saving=true
        Portal.submit(["op":"canvas","action":"save","boardId":boardId,"board":snapshot]){[weak self] reply in
            guard let self else{return}
            self.saving=false
            guard let saved=reply["value"] as? JSON,saved["id"] as? String==self.boardId else{
                self.afterSave=nil;self.busy=false
                self.note=reply["error"] as? String ?? "画布尚未保存，请重试。"
                return
            }
            if self.version==token {
                guard self.adopt(saved) else{self.afterSave=nil;self.busy=false;return}
            }else{
                // Keep edits made during I/O and use the new on-disk revision.
                self.board=saved
            }
            self.flush()
        }
    }
    private func serialize(_ work:@escaping()->Void){
        guard !busy else{return}
        previewVersion+=1
        busy=true;afterSave=work
        socket=nil;pointer=nil
        flush()
    }
    func reloadPacks() {
        Portal.submit(["op":"styleClone","action":"list"]){[weak self] answer in
            guard let self,let rows=answer["value"] as? [JSON] else{return}
            self.availablePacks=rows.filter{$0["schemaVersion"] as? Int==2}
        }
    }
    // Options describe the next run, including a temporary pack. An existing
    // take keeps its renderedLook when the user merely switches the picker.
    func stageLayouts(_ node:CanvasNode,store:RecipeStore)->[String]? {
        let id=overridePack.isEmpty ? store.styleId:overridePack
        let pack=availablePacks.first{$0["id"] as? String==id} ??
            (overridePack.isEmpty ? store.customTheme:nil)
        guard pack?["schemaVersion"] as? Int==2 else{return overridePack.isEmpty ? nil:[]}
        let portrait=node.text("aspect")=="9:16"
        let layout=pack?["layout"] as? JSON
        let names=layout?[portrait ? "allowed9x16":"allowed16x9"] as? [String] ?? []
        return names.filter{ChannelModel.layoutNames[$0] != nil && $0 != "media_overlay" && !(portrait && $0=="split_left")}
    }
    func stageComponents(_ node:CanvasNode)->[String] {
        guard node.text("code").isEmpty else{return []}
        var line=node.text("line").clean
        if line.isEmpty,let source=incoming(node.id,.script).first?.from {
            line=nodes.first{$0.id==source}?.text("line") ?? ""
        }
        let parts=Set(line.components(separatedBy:CharacterSet(charactersIn:"。，：；、！？"))
            .map{$0.clean}.filter{(2...10).contains($0.count)})
        var items=["concept_focus","layered_cutaway"]
        if parts.count>=2 {items+=["flow_journey","timeline_steps"]}
        if parts.count==2 {items.append("dual_compare")}
        return items
    }
    func attach(_ m:ChannelModel,boardId requested:String=""){
        channel=m
        reloadPacks()
        guard !busy else{return}
        if !requested.isEmpty && boardId != requested {open(requested);return}
        guard boardId.isEmpty else{return}
        busy=true
        Portal.submit(["op":"canvas","action":"list"]){[weak self] response in
            guard let self else{return}
            self.busy=false
            guard let list=response["value"] as? [JSON] else{self.note=response["error"] as? String ?? "未读到画布。";return}
            self.boards=list
            if let first=list.first?["id"] as? String {self.open(first)}
            else {self.create()}
        }
    }
    func create(){
        serialize{[weak self] in
            guard let self else{return}
            self.request("create",["name":"分镜试验板 \(self.boards.count+1)"])
        }
    }
    func open(_ id:String){
        serialize{[weak self] in self?.request("recover",["boardId":id])}
    }
    private func request(_ action:String,_ payload:JSON){
        var q=payload
        q["op"]="canvas";q["action"]=action
        if action != "create" && q["boardId"]==nil {q["boardId"]=boardId}
        let job=action=="run" || action=="runAll"
        if job {
            running=(q["nodeId"] as? String) ?? "*"
            note=action=="runAll" ? "按连线顺序生成中，合成需单独启动。":"生成中…"
            timer=Timer.scheduledTimer(withTimeInterval:1,repeats:true){[weak self] _ in self?.progress()}
        }
        Portal.submit(q){[weak self] response in
            guard let self else{return}
            self.timer?.invalidate();self.timer=nil
            if job {self.running=""}
            if job && self.cancelling && response["value"]==nil {
                self.request("recover",["boardId":self.boardId]);return
            }
            let stopped=self.cancelling
            self.cancelling=false;self.busy=false
            guard let saved=response["value"] as? JSON else{
                self.note=response["error"] as? String ?? "没有取得画布结果。"
                return
            }
            let previous=self.boardId
            guard self.adopt(saved) else{return}
            if previous != self.boardId {self.selected=self.nodes.first?.id ?? ""}
            self.thumbs.removeAllObjects()
            self.note=stopped ? "已取消，可在节点上直接重试。":""
            if job {
                let id=payload["nodeId"] as? String
                if let failed=self.nodes.first(where:{$0.state=="failed" && (id==nil || id==$0.id)}){
                    self.selected=failed.id;self.note=failed.text("error")
                }else if let row=self.nodes.first(where:{$0.id==id}),row.kind == .sequence,row.state=="ready" {
                    self.note="成片已登记到待审库。"
                    self.channel?.refresh(quiet:true)
                }else{
                    self.note=action=="runAll" ? "依赖顺序已执行，选择合成器可生成待审成片。":"节点已更新。"
                }
            }
        }
    }
    private func progress(){
        guard isRunning,let file=LocalMedia.file(Package.home.appendingPathComponent("Canvas/"+boardId+"/board.json").path),
              let data=try? Data(contentsOf:file),let value=try? JSONSerialization.jsonObject(with:data) as? JSON,
              value["id"] as? String==boardId,let (rows,_)=decode(value) else{return}
        nodes=rows
    }
    func cancel(){
        guard isRunning,!cancelling else{return}
        cancelling=true;note="正在取消当前画布的生成任务…"
        Portal.stopCanvas(boardId:boardId)
    }
    func renderRecipe(_ store:RecipeStore)->JSON? {
        var recipe=store.recipe
        guard !overridePack.isEmpty else{return recipe}
        guard let pack=store.readStyle(overridePack),pack["schemaVersion"] as? Int==2 else{
            note="找不到所选创作包，请重新选择。";reloadPacks();return nil
        }
        recipe["styleId"]=overridePack;recipe["world"]=pack["baseWorld"];recipe["customTheme"]=pack
        return recipe
    }
    func run(_ nodeId:String?=nil){
        guard !busy,let m=channel else{return}
        if m.recipes.importingPresenter {note="主持人照片正在处理，请稍后运行。";return}
        if let nodeId {pick(nodeId)}
        guard let selectedRecipe=renderRecipe(m.recipes) else{return}
        let localVoice=m.sampleVoice
        serialize{[weak self] in
            self?.startSaved(nodeId,recipe:selectedRecipe,localVoice:localVoice)
        }
    }
    // Saving invalidates dependent outputs. Only the returned revision tells
    // us which nodes are eligible for this run and need a voice credential.
    private func startSaved(_ nodeId:String?,recipe snapshot:JSON,localVoice:String){
        let target=nodes.first{$0.id==nodeId}
        if nodeId != nil && target==nil {busy=false;note="未找到选中的节点。";return}
        var recipe=snapshot
        let relevant=target.map{[$0]} ?? nodes.filter{$0.state=="idle" && $0.kind != .sequence}
        do {recipe=try Self.withCredentials(relevant,edges:edges,recipe:recipe)}
        catch {busy=false;note=error.localizedDescription;return}
        if !localVoice.isEmpty {recipe["localVoice"]=localVoice}
        if recipe["tts"] as? String=="local" && !localVoice.isEmpty {recipe["voice"]=localVoice}
        if let target {
            request("run",["nodeId":target.id,"force":target.state=="ready","recipe":recipe])
        }else{request("runAll",["recipe":recipe])}
    }
    static func withCredentials(_ rows:[CanvasNode],edges:[CanvasEdge],recipe:JSON)throws->JSON {
        func wired(_ row:CanvasNode,_ p:CanvasPort)->Bool {edges.contains{$0.to==row.id && $0.port==p}}
        let avatars=rows.filter{$0.kind == .avatar}
        let needsAvatar = !avatars.isEmpty
        let needsVoice=rows.contains {row in
            if row.kind == .sequence {return row.text("mode")=="voice" && recipe["tts"] as? String=="eleven"}
            return (row.kind == .stage || (row.kind == .avatar && !wired(row,.audio))) &&
                ["eleven","elevenlabs"].contains(row.text("tts"))
        }
        guard needsVoice || needsAvatar else{return recipe}
        let linked=avatars.allSatisfy{wired($0,.image)}
        if !linked && (recipe["presenter"] as? String ?? "").clean.isEmpty {
            throw Direct.Failure(info:"请连接角色参考图或在频道配方选择主持人照片。")
        }
        // A node may use a different voice provider from the channel.
        var request=recipe
        if needsVoice {request["tts"]="eleven"}
        var prepared=try Direct.prepared(request,includeWriting:false,includeMotion:false,voice:needsVoice,
                                         avatar:needsAvatar,interactive:true,hasAvatarImage:linked)
        prepared["tts"]=recipe["tts"]
        return prepared
    }
    func importAsset(){
        guard let row=current,[.character,.script].contains(row.kind),!busy else{return}
        let picker=NSOpenPanel()
        picker.allowedContentTypes=row.kind == .character ? [.jpeg,.png,.webP]:[.plainText,.json]
        picker.canChooseDirectories=false
        picker.prompt=row.kind == .character ? "导入参考图":"导入脚本"
        guard picker.runModal() == .OK,let file=picker.url else{return}
        serialize{[weak self] in self?.request("import",["nodeId":row.id,"path":file.path])}
    }
    func review(){
        guard let row=current,row.kind == .sequence,row.state=="ready",!row.text("filmId").isEmpty,let m=channel else{return}
        let id=row.text("filmId")
        guard m.files.contains(where:{$0.id==id}) else {
            note="此成片不在当前频道，请在所属频道审片。"
            m.refresh(quiet:true);return
        }
        m.navigate(2)
        m.refresh(prefer:id,go:true,quiet:true)
    }
    private func asset(_ path:String)->URL? {
        let root=Package.home.appendingPathComponent("Canvas/"+boardId)
        guard !path.isEmpty,!path.hasPrefix("/"),!path.split(separator:"/").contains("..") else{return nil}
        return LocalMedia.file(root.appendingPathComponent(path).path)
    }
    func thumb(_ row:CanvasNode)->NSImage? {
        let path=row.text("thumbPath").isEmpty && row.kind.outputs.contains(.image) ? row.text("assetPath"):row.text("thumbPath")
        let key=(boardId+"/"+path) as NSString
        if let img=thumbs.object(forKey:key){return img}
        guard let url=asset(path),let img=NSImage(contentsOf:url) else{return nil}
        thumbs.setObject(img,forKey:key);return img
    }
    func preview(_ row:CanvasNode,audio:Bool=false){
        previewVersion+=1
        movie?.pause();movie=nil;image=nil
        if row.kind == .sequence {
            let id=row.text("filmId"), board=boardId, ticket=previewVersion
            guard row.state=="ready",id.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil else{
                note="尚无可播放的本机素材。";return
            }
            // The board spans channels. Look up the committed revision even if the
            // active channel's async film list is empty or still has the old path.
            Portal.submit(["op":"get","id":id]){[weak self] reply in
                guard let self,self.previewVersion==ticket,self.boardId==board,
                      self.current?.id==row.id,self.current?.text("filmId")==id,
                      self.channel?.tab==3 else{return}
                let home=Package.home.appendingPathComponent("Films/"+id).path+"/"
                guard let film=reply["value"] as? JSON,film["id"] as? String==id,
                      film["canvasBoardId"] as? String==board,film["canvasNodeId"] as? String==row.id,
                      let path=film["path"] as? String,path.hasPrefix(home),
                      String(path.dropFirst(home.count)).range(of:"^(rev-[a-f0-9]{32}/)?film\\.mp4$",options:.regularExpression) != nil,
                      let file=LocalMedia.file(path) else{
                    self.note=reply["error"] as? String ?? "找不到该节点的成片，请检查工作区。";return
                }
                self.movie=AVPlayer(url:file)
                self.viewing=true
            }
            return
        }
        if let file=asset(row.text(audio ? "audioPath":"assetPath")) {
            if row.kind.outputs.contains(.image){image=NSImage(contentsOf:file)}
            else {movie=AVPlayer(url:file)}
        }
        if movie==nil && image==nil {note="尚无可播放的本机素材。";return}
        viewing=true
    }
    func pick(_ id:String){
        previewVersion+=1
        selected=id;socket=nil;pointer=nil
    }
    func rename(_ value:String){
        guard !busy else{return}
        name=value;changed()
    }
    func add(_ kind:CanvasKind){
        guard !busy,!boardId.isEmpty else{return}
        let id="n_"+UUID().uuidString.replacingOccurrences(of:"-",with:"")
        let idx=nodes.filter{$0.kind==kind}.count+1
        let aspect=channel?.recipes.draft.aspect ?? "16:9"
        var data:JSON=["id":id,"kind":kind.rawValue,"name":kind.name+" \(idx)","state":"idle","aspect":aspect]
        let point=CGPoint(x:(viewport.width/2-pan.x)/zoom-CanvasNode.width/2,y:(viewport.height/2-pan.y)/zoom-CanvasNode.height/2)
        var loc=point
        while nodes.contains(where:{abs($0.origin.x-loc.x)<42 && abs($0.origin.y-loc.y)<42}){
            loc.y+=CanvasNode.height+36
            if screen(loc).y>viewport.height-80 {loc.y=point.y;loc.x+=CanvasNode.width+60}
        }
        data["x"]=Double(loc.x);data["y"]=Double(loc.y)
        switch kind {
        case .video:
            data["duration"]=5;data["mode"]="text_to_video";data["referenceFormat"]="image_urls";data["resolution"]="720p"
        case .image:data["resolution"]="default"
        case .script:data["shot"]="\(idx)";data["duration"]=5
        case .stage,.avatar:
            let settings=channel?.recipes.draft
            data["tts"]=settings?.tts ?? "local"
            let saved=settings?.voice ?? "Tingting"
            let voice=channel?.sampleVoice ?? ""
            data["voice"]=settings?.tts=="eleven" ? (settings?.elevenVoice ?? ""):(voice.isEmpty ? saved:voice)
            data["rate"]=settings?.rate ?? 210;data["board"]=0
        case .sequence:data["mode"]="auto"
        case .character:break
        }
        guard let node=CanvasNode(data) else{return}
        nodes.append(node);pick(id);note="";changed()
        if !CGRect(origin:.zero,size:viewport).contains(screen(node.center)){fit()}
    }
    func remove(){
        guard !busy,let row=current else{return}
        nodes.removeAll{$0.id==row.id};edges.removeAll{$0.from==row.id || $0.to==row.id}
        pick(nodes.last?.id ?? "");changed()
    }
    func set(_ key:String,_ value:Any,id:String) {
        guard !busy,let i=nodes.firstIndex(where:{$0.id==id}) else{return}
        if let text=value as? String,nodes[i].text(key)==text {return}
        if let number=value as? Int,nodes[i].data[key] as? Int==number {return}
        nodes[i].data[key]=value
        changed()
    }
    func incoming(_ id:String,_ p:CanvasPort?=nil)->[CanvasEdge]{
        edges.filter{$0.to==id && (p==nil || p==$0.port)}
    }
    func disconnect(_ edge:CanvasEdge){
        guard !busy else{return}
        edges.removeAll{$0==edge};changed()
    }
    func reorder(_ edge:CanvasEdge,_ direction:Int){
        guard !busy else{return}
        let same=edges.indices.filter{edges[$0].to==edge.to && edges[$0].port==edge.port}
        guard let i=same.firstIndex(where:{edges[$0]==edge}),same.indices.contains(i+direction) else{return}
        edges.swapAt(same[i],same[i+direction]);changed()
    }
    @discardableResult func connect(_ from:String,_ to:String,_ port:CanvasPort)->Bool {
        guard !busy,let src=nodes.first(where:{$0.id==from}),let dst=nodes.first(where:{$0.id==to}) else{return false}
        socket=nil;pointer=nil
        guard dst.kind.accepts(src.kind,port) else{
            note=dst.kind == .avatar && port == .audio ? "请连接配音与白棚的配音输出。":"请选择相同颜色的输入端口。";return false
        }
        let link=CanvasEdge(from:from,to:to,port:port)
        if edges.contains(link){note="这两个端口已经连接。";return false}
        var stack=[to],visited=Set<String>()
        while let item=stack.popLast(){
            if item==from {note="连线将形成循环，请选择其他节点。";return false}
            if visited.insert(item).inserted{stack+=edges.filter{$0.from==item}.map(\.to)}
        }
        let n=incoming(to,port).count
        let limit=dst.kind.capacity(port)
        guard n<limit else {note="此输入已满，请先移除原有连线。";return false}
        edges.append(link);pick(to);note="";changed()
        return true
    }
    func socketStart(_ row:CanvasNode,_ p:CanvasPort,_ location:CGPoint) {
        guard !busy else{return}
        socket=CanvasSocket(node:row.id,port:p);pointer=location
    }
    func socketEnd(_ location:CGPoint){
        guard let active=socket else{return}
        pointer=nil
        if let node=nodes.reversed().first(where: {row in
            guard row.kind.inputs.contains(active.port) else{return false}
            let point=screen(row.port(active.port,out:false))
            return hypot(point.x-location.x,point.y-location.y)<24 ||
                CGRect(origin:screen(row.origin),size:CGSize(width:CanvasNode.width*zoom,height:CanvasNode.height*zoom)).contains(location)
                    && row.id != active.node
        }){
            connect(active.node,node.id,active.port)
        }else {note="点击目标节点左侧的「\(active.port.label)」端口，或点空白取消。"}
    }
    func input(_ node:CanvasNode,_ p:CanvasPort){
        if let socket, socket.port==p {connect(socket.node,node.id,p)}
        else {pick(node.id);note="从其他节点右侧的「\(p.label)」端口拖到这里。"}
    }
    func screen(_ p:CGPoint)->CGPoint{CGPoint(x:p.x*zoom+pan.x,y:p.y*zoom+pan.y)}
    private func bound(_ x:CGFloat)->CGFloat {min(1_000_000,max(-1_000_000,x))}
    private func move(_ id:String,_ p:CGPoint){
        guard let i=nodes.firstIndex(where:{$0.id==id}) else{return}
        nodes[i].data["x"]=Double(bound(p.x));nodes[i].data["y"]=Double(bound(p.y))
    }
    func drag(_ row:CanvasNode,_ offset:CGSize){
        guard !busy else{return}
        if dragAnchor==nil{dragAnchor=row.origin;pick(row.id)}
        guard let start=dragAnchor else{return}
        move(row.id,CGPoint(x:start.x+offset.width/zoom,y:start.y+offset.height/zoom))
    }
    func endDrag(){
        guard dragAnchor != nil else{return}
        dragAnchor=nil;changed()
    }
    func shift(_ shift:CGSize){
        guard !busy else{return}
        if panAnchor==nil{panAnchor=pan}
        guard let start=panAnchor else{return}
        pan=CGPoint(x:bound(start.x+shift.width),y:bound(start.y+shift.height))
    }
    func endShift(){
        guard panAnchor != nil else{return}
        panAnchor=nil;changed()
    }
    func magnify(_ factor:CGFloat,continuous:Bool=false){
        guard !busy else{return}
        if continuous && scaleAnchor==nil {scaleAnchor=zoom}
        let newZoom=min(4,max(0.2,(scaleAnchor ?? zoom)*factor))
        let center=CGPoint(x:viewport.width/2,y:viewport.height/2)
        pan=CGPoint(x:bound(center.x-(center.x-pan.x)*newZoom/zoom),y:bound(center.y-(center.y-pan.y)*newZoom/zoom))
        zoom=newZoom
        if !continuous{changed()}
    }
    func endScale(){scaleAnchor=nil;if !busy{changed()}}
    func fit(){
        guard !busy,!nodes.isEmpty else{return}
        let xs=nodes.map{$0.origin.x},ys=nodes.map{$0.origin.y}
        let x=xs.min()!,y=ys.min()!
        let w=xs.max()!-x+CanvasNode.width,h=ys.max()!-y+CanvasNode.height
        zoom=max(0.2,min(1.2,(viewport.width-54)/w,(viewport.height-70)/h))
        pan=CGPoint(x:bound((viewport.width-w*zoom)/2-x*zoom),y:bound((viewport.height-30-h*zoom)/2-y*zoom))
        changed()
    }
    func arrange(){
        guard !busy,!nodes.isEmpty else{return}
        var columns=[String:Int]()
        for _ in nodes.indices{
            for row in nodes {
                let links=incoming(row.id)
                if links.allSatisfy({columns[$0.from] != nil}) {
                    columns[row.id]=(links.compactMap{columns[$0.from]}.max() ?? -1)+1
                }
            }
            if columns.count==nodes.count{break}
        }
        let layers=Dictionary(grouping:nodes){columns[$0.id] ?? 0}
        for (layer,rows) in layers{
            for (i,node) in rows.enumerated(){
                let y=(Double(i)-Double(rows.count-1)/2)*(CanvasNode.height+26)
                move(node.id,CGPoint(x:CGFloat(layer)*(CanvasNode.width+70),y:y))
            }
        }
        fit()
    }
}
