import SwiftUI
import AVKit
import UniformTypeIdentifiers

private enum StyleColors {
    static let keys=["base","surfaceDark","ink","accent","aux","warn","mint"]
    static let names=["背景","暗面","正文","强调","辅助","提示","薄荷"]
    static func value(_ hex:String)->Color {
        let rgb=UInt32(hex.dropFirst(),radix:16) ?? 0
        return Color(.sRGB,red:Double(rgb>>16)/255,green:Double(rgb>>8 & 255)/255,blue:Double(rgb & 255)/255)
    }
    static func hex(_ color:Color)->String {
        guard let c=NSColor(color).usingColorSpace(.sRGB) else{return "#000000"}
        return "#"+[c.redComponent,c.greenComponent,c.blueComponent].map{
            String(format:"%02x",Int((min(1,max(0,$0))*255).rounded()))
        }.joined()
    }
    static func contrast(_ palette:[String:String])->Double {
        func luminance(_ hex:String)->Double {
            let rgb=UInt32(hex.dropFirst(),radix:16) ?? 0
            let values=[rgb>>16,rgb>>8 & 255,rgb & 255].map{channel -> Double in
                let v=Double(channel)/255
                return v<=0.04045 ? v/12.92:pow((v+0.055)/1.055,2.4)
            }
            return 0.2126*values[0]+0.7152*values[1]+0.0722*values[2]
        }
        let a=luminance(palette["base"] ?? ""),b=luminance(palette["ink"] ?? "")
        return (max(a,b)+0.05)/(min(a,b)+0.05)
    }
}

struct StylePaletteStrip:View {
    let theme:JSON
    var body:some View {
        let palette=theme["palette"] as? [String:String] ?? [:]
        HStack(spacing:2) {
            ForEach(StyleColors.keys,id:\.self){key in
                Circle().fill(StyleColors.value(palette[key] ?? ""))
                    .frame(width:13,height:13).overlay(Circle().stroke(ink.opacity(0.1)))
            }
        }
    }
}

final class StyleCloneModel:ObservableObject {
    @Published private(set) var theme:JSON
    @Published private(set) var library:[JSON]=[]
    @Published private(set) var working=false
    @Published var note=""
    @Published var topic="" {didSet {if topic != oldValue && isPack {clearPreview();note=""}}}
    @Published private(set) var player:AVPlayer?
    @Published private(set) var poster:NSImage?
    @Published private(set) var samples=[NSImage]()
    @Published var confirming=false
    @Published var comparison:PackTrial?
    @Published var rollback:PackRollback?
    @Published private(set) var revisions=[Int]()
    @Published private(set) var hints=[String]()
    @Published private(set) var draftPack:JSON?
    var editingRevision:Bool {isPack && saved && modified}
    private var pending:(()->Void)?
    private var modified=false
    private var loaded=false
    init(theme:JSON=[:],preview:URL?=nil) {
        self.theme=theme
        loaded = !theme.isEmpty
        images()
        if let preview,preview.isFileURL {showPreview(preview)}
    }
    var id:String {theme["id"] as? String ?? ""}
    var palette:[String:String] {theme["palette"] as? [String:String] ?? [:]}
    var metrics:JSON {theme["metrics"] as? JSON ?? [:]}
    var isPack:Bool {theme["schemaVersion"] as? Int==2}
    func adopt(_ pack:JSON){select(pack,dirty:true)}
    func adoptMeasurement(_ analysis:JSON){
        // A probe's cache key must never choose an existing shared revision as a write target.
        var fresh=analysis
        fresh["id"]="style_"+UUID().uuidString.replacingOccurrences(of:"-",with:"").lowercased()
        fresh["revision"]=1;fresh["exemplars"]=[JSON]();fresh["digest"]=nil
        adopt(fresh)
    }
    static func menuTitle(_ style:JSON)->String {
        let name=style["name"] as? String ?? "未命名画风"
        let suffix=String((style["id"] as? String ?? "").suffix(6))
        let version=(style["revision"] as? Int).map{" · 第 "+String($0)+" 版"} ?? ""
        return name+" · "+suffix+version
    }
    var saved:Bool {library.contains{$0["id"] as? String==id}}
    var issue:String? {
        if id.isEmpty {return nil}
        let name=(theme["name"] as? String ?? "").clean
        if !(1...80).contains(name.unicodeScalars.count) {return "请填写 1 至 80 字的画风名称。"}
        if ["videoPromptPrefix","codeSceneHint"].contains(where:{!(1...800).contains((theme[$0] as? String ?? "").clean.unicodeScalars.count)}){
            return "请填写两段描述，每段 1 至 800 字。"
        }
        if isPack {
            let text=((theme["director"] as? JSON)?["visualMetaphorStyle"] as? String ?? "").clean
            if !(1...800).contains(text.unicodeScalars.count){return "请填写 1 至 800 字的导演文法。"}
        }
        return nil
    }
    private func images(){
        samples=(theme["thumbs"] as? [String] ?? []).prefix(6).compactMap {path in
            guard let url=LocalMedia.file(path),
                  url.path.hasPrefix(Package.home.appendingPathComponent("Styles/"+id+"/thumbs").path+"/"),
                  ["jpg","jpeg"].contains(url.pathExtension.lowercased()) else{return nil}
            return NSImage(contentsOf:url)
        }
    }
    private func showPreview(_ url:URL) {
        player?.pause()
        let av=AVPlayer(url:url)
        player=av
        poster=nil
        let generator=AVAssetImageGenerator(asset:AVURLAsset(url:url))
        generator.appliesPreferredTrackTransform=true
        generator.maximumSize=CGSize(width:850,height:850)
        generator.generateCGImageAsynchronously(for:CMTime(seconds:1.2,preferredTimescale:600)){[weak self] image,_,_ in
            guard let image else{return}
            DispatchQueue.main.async {
                if let self,self.player===av,av.rate==0 {self.poster=NSImage(cgImage:image,size:.zero)}
            }
        }
    }
    func play(){poster=nil;player?.play()}
    private func clearPreview(){player?.pause();player=nil;poster=nil}
    private func select(_ item:JSON,dirty:Bool=false){
        if item["id"] as? String != id {revisions=[];hints=[];draftPack=nil}
        comparison=nil;rollback=nil
        theme=item;modified=dirty
        note=""
        clearPreview()
        images()
    }
    func replacing(_ action:@escaping ()->Void) {
        if modified {pending=action;confirming=true}
        else {action()}
    }
    func resolve(_ accept:Bool) {
        let action=pending;pending=nil
        if accept {action?()}
    }
    func openSelected(_ item:JSON){select(item)}
    func open(_ item:JSON){replacing{[weak self] in self?.select(item)}}
    private func change(_ key:String,_ value:Any,_ group:String="") {
        guard !working else{return}
        if group.isEmpty {theme[key]=value}
        else {
            var part=theme[group] as? JSON ?? [:]
            part[key]=value
            theme[group]=part
        }
        if isPack && ["videoPromptPrefix","codeSceneHint"].contains(key){
            var direction=theme["director"] as? JSON ?? [:]
            direction[key]=value
            theme["director"]=direction
            theme[key]=value
        }
        comparison=nil
        modified=true;note=""
        clearPreview()
    }
    func field<T>(_ key:String,_ fallback:T,_ group:String="")->Binding<T> {
        Binding(get:{
            let part=group.isEmpty ? self.theme:self.theme[group] as? JSON ?? [:]
            return part[key] as? T ?? fallback
        },set:{self.change(key,$0,group)})
    }
    func drift(_ axis:Int)->Binding<Double>{
        let xy=field("drift",[0.0,0.0],"motion")
        return Binding(get:{xy.wrappedValue.count==2 ? xy.wrappedValue[axis]:0},set:{v in
            var pair=xy.wrappedValue.count==2 ? xy.wrappedValue:[0.0,0.0]
            pair[axis]=v
            xy.wrappedValue=pair
        })
    }
    func color(_ key:String)->Binding<Color> {
        Binding(get:{StyleColors.value(self.palette[key] ?? "#000000")},
                set:{self.change(key,StyleColors.hex($0),"palette")})
    }
    // Every action occupies one worker slot. No implicit AI requests or retry loop.
    private func submit(_ action:String,_ payload:JSON,_ progress:String,finish:@escaping(Any)->Void){
        guard !working else{return}
        working=true;note=progress
        var request=payload
        request["op"]="styleClone";request["action"]=action
        Portal.submit(request){r in
            self.working=false
            guard let result=r["value"] else{
                self.note=r["error"] as? String ?? "操作未完成，请重试。"
                return
            }
            self.note=""
            finish(result)
        }
    }
    func load(_ selected:String){
        guard !loaded else{return}
        loaded=true
        submit("list",[:],"读取本机画风…"){value in
            self.library=value as? [JSON] ?? []
            if let current=self.library.first(where:{$0["id"] as? String==selected}) {self.select(current)}
        }
    }
    func choose(){
        let panel=NSOpenPanel()
        panel.canChooseDirectories=false
        panel.allowsMultipleSelection=true
        panel.allowedContentTypes=[.mpeg4Movie,.quickTimeMovie,.png,.jpeg,.webP]+[UTType(filenameExtension:"m4v")].compactMap{$0}
        panel.message="选择 1 条视频或 1 至 6 张参考图。视频仅读取前 120 秒。"
        panel.prompt="本机抽样"
        guard panel.runModal() == .OK else{return}
        let urls=panel.urls
        let images=(1...6).contains(urls.count) && urls.allSatisfy {["png","jpg","jpeg","webp"].contains($0.pathExtension.lowercased())}
        let video=urls.count==1 && ["mp4","mov","m4v"].contains(urls[0].pathExtension.lowercased())
        guard images || video else{note="请选择 1 条视频，或 1 至 6 张参考图。";return}
        submit("extract",["paths":urls.map(\.path)],"正在本机抽样与测量…"){value in
            guard let style=value as? JSON else{self.note="未能提取画风。";return}
            self.select(style,dirty:true)
            self.note="已提取画风。点击色板可以微调。"
        }
    }
    func refine(_ store:RecipeStore) {
        let engine=store.draft.engine
        guard engine != "local" else{note="请先在频道配方选择写稿模型。";return}
        if engine=="api" && store.draft.model.clean.isEmpty {note="请先在配方里填写写稿模型 ID。";return}
        do{
            let selected=store.recipe.filter{["engine","model","apiBase"].contains($0.key)}
            let prepared=try Direct.prepared(selected,includeMotion:false)
            submit("refine",["theme":theme,"recipe":prepared],"仅向模型发送测量值和色板…"){value in
                guard let style=value as? JSON else{self.note="未能精调，原描述已保留。";return}
                self.select(style,dirty:true)
                self.note="已更新两段描述，请检查后保存。"
            }
        }catch{note=error.localizedDescription}
    }
    func preview(_ aspect:String) {
        player?.pause()
        submit("preview",["theme":theme,"aspect":aspect,"topic":topic.clean],isPack ? "本机绘制 3 镜试片…":"正在本机渲染 180 帧…"){value in
            guard let path=(value as? JSON)?["path"] as? String,let url=LocalMedia.file(path),
                  url.path==Package.home.appendingPathComponent("Styles/"+self.id+"/preview.mp4").path else{
                self.note="试片未生成。";return
            }
            self.showPreview(url)
            self.note="试片已就绪，点击播放。"
        }
    }
    func save(_ store:RecipeStore,apply:Bool,done:@escaping()->Void) {
        let channel=store.channelId
        func finish(){
            if !apply {self.note="已保存到本机画风库。";return}
            guard store.channelId==channel else{self.note="频道已切换，画风已保存在本机。";return}
            if store.applyStyle(self.id){done()}
            else {self.note="画风已入库，频道配方未保存。"+(store.validation ?? store.warning)}
        }
        if saved && !modified {finish();return}
        if editingRevision && apply {note="请先对比三题并更新共享包，或另存为副本。";return}
        submit("save",["theme":theme,"copy":saved],"正在保存本机画风…"){value in
            guard let result=value as? JSON,result["id"] is String else{self.note="未能保存画风。";return}
            self.select(result)
            self.library.insert(result,at:0)
            finish()
        }
    }
}

extension StyleCloneModel {
    private func info(_ raw:Any,store:RecipeStore,updated:Bool) {
        guard let reply=raw as? JSON,let current=reply["theme"] as? JSON,
              current["id"] as? String==id,current["schemaVersion"] as? Int==2 else{
            note="共享创作包状态异常，请重新打开。";return
        }
        let draft=reply["draft"] as? JSON
        draftPack=draft?["id"] as? String==id ? draft:nil
        revisions=Array((reply["revisions"] as? [Int] ?? []).prefix(5))
        hints=reply["hints"] as? [String] ?? []
        if let position=library.firstIndex(where:{$0["id"] as? String==id}) {library[position]=current}
        if updated || !modified {select(current)}
        store.refreshStyle(id)
    }
    func libraryInfo(_ store:RecipeStore) {
        guard isPack,saved,!working else{return}
        submit("libraryInfo",["styleId":id],"读取共享创作包…"){self.info($0,store:store,updated:false)}
    }
    var hasNewExemplars:Bool {
        guard let draftPack else{return false}
        func ids(_ value:JSON)->[String] {
            (value["exemplars"] as? [JSON] ?? []).compactMap{$0["id"] as? String}
        }
        return ids(draftPack) != ids(theme)
    }
    func openDraft(){
        guard let draftPack,!working,hasNewExemplars else{return}
        // A collection draft only contributes exemplars. Keep the user's local edits.
        var proposal=theme
        proposal["exemplars"]=draftPack["exemplars"]
        adopt(proposal)
        note="已载入标杆镜，并保留其他编辑。"
    }
    func compare(_ store:RecipeStore) {
        guard !working,issue==nil,saved,isPack,modified else{return}
        guard !hasNewExemplars else{note="请先载入修订草案中的标杆镜。";return}
        player?.pause()
        comparison=nil
        submit("compare",["styleId":id,"theme":theme,"aspect":store.draft.aspect ?? "16:9"],
               "正在本机渲染三组新旧试片…"){reply in
            guard let value=reply as? JSON,let trial=PackTrial(value,styleId:self.id) else{
                self.note="三题试片不完整，请重新对比。";return
            }
            self.comparison=trial
        }
    }
    func publish(_ trial:PackTrial,_ store:RecipeStore){
        guard !working,trial.id==comparison?.id,trial.styleId==id,editingRevision,issue==nil else{return}
        comparison=nil
        submit("publish",["styleId":id,"previewDigest":trial.digest,"confirmed":true],"正在更新共享创作包…"){reply in
            self.info(reply,store:store,updated:true)
            if self.note.isEmpty {self.note="已更新共享包，新修订从下批开始生效。"}
        }
    }
    func restore(_ target:PackRollback,_ store:RecipeStore){
        guard !working,saved,isPack,target.styleId==id,revisions.contains(target.revision) else{return}
        rollback=nil
        submit("rollback",["styleId":id,"revision":target.revision,"confirmed":true],"正在恢复共享创作包…"){reply in
            self.info(reply,store:store,updated:true)
            if self.note.isEmpty {self.note="已恢复第 \(target.revision) 版内容，现有成片保持不变。"}
        }
    }
    func exportSkill(reveal:Bool=true){
        guard saved,isPack,!working else{return}
        submit("export",["styleId":id],"正在生成本机 SKILL.md…"){raw in
            guard let value=raw as? JSON,let url=LocalMedia.file(value["path"] as? String ?? ""),
                  url.path.hasPrefix(Package.home.appendingPathComponent("Styles").path+"/"),url.lastPathComponent=="SKILL.md" else{
                self.note="文件不可用，请重新导出。";return
            }
            self.note="已导出共享版 SKILL.md。"
            if reveal {NSWorkspace.shared.activateFileViewerSelecting([url])}
        }
    }
}

struct StyleCloneSheet:View {
    @ObservedObject var store:RecipeStore
    @StateObject private var model:StyleCloneModel
    @StateObject private var deep:DeepStyleModel
    private final class Selection:ObservableObject {
        @Published var tab:Int
        init(_ tab:Int){self.tab=tab}
    }
    @StateObject private var selection:Selection
    @Environment(\.dismiss) private var dismiss
    init(store:RecipeStore,model:StyleCloneModel=StyleCloneModel(),deep:DeepStyleModel=DeepStyleModel(),tab:Int=0){
        _deep=StateObject(wrappedValue:deep)
        _selection=StateObject(wrappedValue:Selection(tab))
        self.store=store
        _model=StateObject(wrappedValue:model)
    }
    private var header:some View {
        HStack(spacing:14){
            Image(systemName:"swatchpalette.fill").font(.title2).foregroundStyle(accent)
            VStack(alignment:.leading,spacing:4) {
                Text("复刻与创作").font(.title2.bold())
                Text(selection.tab==1 ? "先本机测量，确认后才发送画面。":model.isPack && selection.tab==2 ? "共享使用，随时切换。":"本机抽样 · 视频前 120 秒或 1 至 6 张图").foregroundStyle(muted).font(.caption)
            }
            Spacer()
            Picker("复刻方式",selection:$selection.tab){
                Text("快速复刻").tag(0)
                Text("深度拆片学习").tag(1)
                if model.isPack {Text("创作包编辑").tag(2)}
            }.labelsHidden().pickerStyle(.segmented).frame(width:model.isPack ? 308:202)
            Menu {
                ForEach(model.library.indices,id:\.self){i in
                    let style=model.library[i]
                    Button(StyleCloneModel.menuTitle(style)){
                        model.replacing{model.openSelected(style);selection.tab=model.isPack ? 2:0}
                    }
                }
            } label:{Label("已存画风 · \(model.library.count)",systemImage:"square.stack")}
                .disabled(model.library.isEmpty).fixedSize()
            if selection.tab==0 {
                Button {model.replacing{model.choose()}} label:{Label("选择参考素材",systemImage:"photo.on.rectangle")}
                    .controlSize(.large)
            }
        }
    }
    private var welcome:some View {
        VStack(spacing:16){
            Image(systemName:"photo.stack").font(.system(size:42,weight:.light)).foregroundStyle(accent)
            Text("从喜欢的画面开始").font(.title2.bold())
            Text("1 条视频   MP4 / MOV / M4V\n1 至 6 张图片   PNG / JPG / WEBP")
                .multilineTextAlignment(.center).lineSpacing(6).foregroundStyle(muted)
            Button("本机抽样"){model.replacing{model.choose()}}.controlSize(.large).buttonStyle(.borderedProminent)
        }.frame(maxWidth:.infinity,maxHeight:.infinity).background(fog,in:RoundedRectangle(cornerRadius:12))
    }
    private var sampleInfo:some View {
        let m=model.metrics
        let cuts=m["cuts"] as? Int ?? 0
        let frames=m["frames"] as? Int ?? 0
        let length=m["averageShotSeconds"] as? Double ?? 0
        return VStack(alignment:.leading,spacing:10){
            HStack {
                Label("参考抽样",systemImage:"rectangle.stack").fontWeight(.semibold)
                Spacer()
                Text("\(frames) 帧").foregroundStyle(muted)
            }
            LazyVGrid(columns:Array(repeating:GridItem(.flexible(),spacing:5),count:3),spacing:5){
                ForEach(model.samples.indices,id:\.self){i in
                    Color.clear.aspectRatio(16/9,contentMode:.fit)
                        .overlay(Image(nsImage:model.samples[i]).resizable().scaledToFill())
                        .clipShape(RoundedRectangle(cornerRadius:6))
                }
            }
            HStack(spacing:8){
                Text(m["tone"] as? String ?? "中间调").fontWeight(.medium)
                Text("·")
                Text(m["motion"] as? String ?? "变化舒缓")
                Spacer()
                if length>0 {Text(String(format:"%d 次切换  ·  均长 %.1f 秒",cuts,length)).foregroundStyle(muted)}
            }.font(.system(size:12)).lineLimit(1).minimumScaleFactor(0.8)
        }
    }
    private var preview:some View {
        VStack(alignment:.leading,spacing:10){
            HStack {
                Label("本机试片",systemImage:"play.rectangle").fontWeight(.semibold)
                Spacer()
                Text((store.draft.aspect ?? "16:9")+"   ·   60 fps").foregroundStyle(muted)
            }
            Color.black.aspectRatio(16/9,contentMode:.fit).overlay {
                if let player=model.player {
                    FilmPlayer(player:player)
                    if let poster=model.poster {
                        Color.black.overlay(Image(nsImage:poster).resizable().scaledToFit())
                        Button {model.play()} label:{
                            Image(systemName:"play.circle.fill").font(.system(size:40)).foregroundStyle(.white).shadow(radius:4)
                        }.buttonStyle(.plain).accessibilityLabel("播放试片")
                    }
                } else {
                    ZStack {
                        StyleColors.value(model.palette["base"] ?? "")
                        VStack(spacing:12){
                            Image(systemName:"play.rectangle").font(.system(size:30,weight:.light))
                            Text("调整画风后生成试片").font(.subheadline)
                        }.foregroundStyle(StyleColors.value(model.palette["ink"] ?? ""))
                    }
                }
            }.clipShape(RoundedRectangle(cornerRadius:9))
            if model.isPack {
                HStack {
                    TextField("试片选题，留空使用内置题",text:$model.topic)
                    Menu("选题") {
                        ForEach(["光纤怎样传递信号","单价与总价","声音的传播"],id:\.self){text in
                            Button(text){model.topic=text}
                        }
                    }.fixedSize()
                }
            }
            Button {model.preview(store.draft.aspect ?? "16:9")} label:{
                Label(model.isPack ? "生成三镜试片 · 约 10 秒":"生成 3 秒试片预览",systemImage:"film").frame(maxWidth:.infinity)
            }.controlSize(.large).disabled(model.issue != nil)
        }
    }
    private var swatches:some View {
        let contrast=StyleColors.contrast(model.palette)
        return VStack(alignment:.leading,spacing:9) {
            HStack {
                Text("复刻色板").fontWeight(.semibold)
                Spacer()
                Text(contrast<7 ? "生成时自动校准至 7:1 以上":String(format:"正文对比度   %.2f : 1",contrast))
                    .font(.caption).foregroundStyle(contrast<7 ? Color.orange:muted)
            }
            HStack(spacing:6) {
                ForEach(StyleColors.keys.indices,id:\.self){i in
                    let key=StyleColors.keys[i]
                    VStack(spacing:4){
                        ColorPicker(StyleColors.names[i],selection:model.color(key),supportsOpacity:false)
                            .labelsHidden().controlSize(.large)
                        Text(StyleColors.names[i]).font(.caption)
                        Text(model.palette[key] ?? "").font(.system(size:10,design:.monospaced)).foregroundStyle(muted)
                    }.frame(maxWidth:.infinity)
                }
            }
        }
    }
    private func slider(_ name:String,_ value:Binding<Double>,_ bounds:ClosedRange<Double>,_ step:Double,_ format:String)->some View {
        HStack(spacing:6){
            Text(name)
            Slider(value:value,in:bounds,step:step).accessibilityLabel(name)
            Text(String(format:format,value.wrappedValue)).monospacedDigit().frame(width:44,alignment:.trailing)
        }.font(.system(size:12)).foregroundStyle(muted)
    }
    private var controls:some View {
        VStack(alignment:.leading,spacing:10){
            HStack(spacing:14){
                Text("镜头与标题").fontWeight(.semibold)
                Spacer()
                Toggle("衬线标题",isOn:model.field("serifTitle",false,"typography"))
                Text("节奏").fixedSize()
                Picker("节奏",selection:model.field("cutPace","medium","motion")){
                    Text("缓").tag("slow");Text("中").tag("medium");Text("快").tag("fast")
                }.labelsHidden().pickerStyle(.segmented).frame(width:112)
            }
            HStack(spacing:18){
                slider("水平漂移",model.drift(0),0...36,1,"%.0f")
                slider("垂直漂移",model.drift(1),0...36,1,"%.0f")
            }
            HStack(spacing:18){
                slider("缩放脉冲",model.field("pulse",0.03,"motion"),0.005...0.12,0.005,"%.3f")
                slider("标题大小",model.field("titleScale",1.0,"typography"),0.8...1.25,0.01,"%.2f")
            }
        }
    }
    private var prompts:some View {
        VStack(alignment:.leading,spacing:6){
            HStack {
                Text("画面描述").fontWeight(.semibold)
                Spacer()
                if !model.isPack {
                    Button{model.refine(store)} label:{Label("AI 精调描述",systemImage:"sparkles")}
                        .disabled(store.draft.engine=="local" || model.issue != nil)
                }
            }
            Text(model.isPack ? "主要情节保留在前，补充画面描述仅用于视觉表达。":store.draft.engine=="local" ? "配置写稿模型后可选用 AI 精调。":"每次点击仅向写稿模型发送一次测量数据和色板。")
                .font(.caption).foregroundStyle(muted)
            Text("VidMuse 画面描述").font(.caption.weight(.semibold))
            TextField("灯光、材质、构图",text:model.field("videoPromptPrefix",""),axis:.vertical).lineLimit(2...4)
            Text("代码动画提示词").font(.caption.weight(.semibold))
            TextField("几何与排版风格",text:model.field("codeSceneHint",""),axis:.vertical).lineLimit(2...4)
        }
    }
    private func sampleRole(_ item:JSON)->String{
        let names=["hook":"开场","data":"数据","comparison":"对比","mechanism":"机制","journey":"路径","sequence":"步骤","idea":"概念","conclusion":"结论"]
        return names[item["role"] as? String ?? ""] ?? "示例"
    }
    private var packInfo:some View {
        ScrollView {
            VStack(alignment:.leading,spacing:9) {
                HStack {
                    Text(model.saved ? "共享创作包 · 第 \(model.theme["revision"] as? Int ?? 1) 版":"新创作包").font(.headline)
                    Spacer()
                    let samples=model.theme["exemplars"] as? [JSON] ?? []
                    Text("标杆镜 \(samples.count) / 8").foregroundStyle(muted)
                }
                HStack{StylePaletteStrip(theme:model.theme);Text(model.theme["name"] as? String ?? "").lineLimit(1)}
                if model.saved {
                    HStack {
                        if model.hasNewExemplars {Button("载入修订草案"){model.openDraft()}}
                        Menu("回退"){
                            ForEach(model.revisions,id:\.self){rev in
                                Button("恢复第 \(rev) 版"){model.rollback=PackRollback(styleId:model.id,revision:rev)}
                            }
                        }.fixedSize().disabled(model.revisions.isEmpty)
                        Button("导出 SKILL.md"){model.exportSkill()}.help("导出当前共享版，不包含尚未生效的改动。")
                    }.controlSize(.small)
                    ForEach(model.hints.indices,id:\.self){i in
                        Label(model.hints[i],systemImage:"lightbulb").font(.caption).foregroundStyle(accent)
                            .fixedSize(horizontal:false,vertical:true)
                    }
                    if let refs=model.theme["exemplars"] as? [JSON],!refs.isEmpty {
                        DisclosureGroup("查看标杆镜"){
                            ForEach(refs.indices,id:\.self){i in
                                Text(sampleRole(refs[i])+" · "+(refs[i]["summary"] as? String ?? ""))
                                    .font(.caption).fixedSize(horizontal:false,vertical:true)
                            }
                        }
                    }
                }
                Text(model.editingRevision ? "修改仅在本机。对比三题后可更新共享版，或另存副本。":"已开工的批次沿用原版，不受修改影响。").foregroundStyle(muted).font(.caption)
            }.frame(maxWidth:.infinity,alignment:.leading)
        }
    }
    private var editor:some View {
        HStack(alignment:.top,spacing:22) {
            VStack(alignment:.leading,spacing:18) {
                if model.isPack {
                    packInfo.frame(height:139)
                }else{sampleInfo}
                Spacer(minLength:0)
                preview
            }.padding(16).frame(width:390).background(fog,in:RoundedRectangle(cornerRadius:12))
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    HStack {
                        TextField("画风名称",text:model.field("name","")).fontWeight(.medium)
                        Picker("基底",selection:model.field("baseWorld",RecipeStore.worlds[0])){
                            ForEach(RecipeStore.worlds.indices,id:\.self){i in
                                Text(["苹果白棚","编辑纸本","电影片场","深蓝影院"][i]).tag(RecipeStore.worlds[i])
                            }
                        }.frame(width:142)
                    }
                    if model.isPack {
                        PackInsights(theme:model.theme,grammar:model.field("visualMetaphorStyle","","director"))
                    }
                    swatches
                    Divider()
                    controls
                    Divider()
                    prompts
                }.padding(.trailing,6).padding(.vertical,3)
            }
        }
    }
    private var footer:some View {
        HStack(spacing:12){
            if model.working {ProgressView().controlSize(.small)}
            Text(model.issue ?? (model.note.isEmpty ? "当前频道  ·  "+store.channel:model.note))
                .foregroundStyle(model.issue != nil ? Color.red:muted).lineLimit(2)
            Spacer()
            Button("关闭"){model.replacing{dismiss()}}.keyboardShortcut(.cancelAction)
            if selection.tab != 1 && !model.id.isEmpty && (!model.isPack || selection.tab==2) {
                if model.editingRevision {
                    Button("另存副本"){model.save(store,apply:false){}}.disabled(model.issue != nil)
                    Button("对比三题并修订…"){model.compare(store)}
                        .disabled(model.issue != nil).buttonStyle(.borderedProminent)
                }else{
                    if !model.isPack || !model.saved {
                        Button(model.isPack ? "存入共享创作库":"仅存画风"){model.save(store,apply:false){}}
                            .disabled(model.issue != nil)
                    }
                    Button(model.saved && model.isPack ? "用于当前频道":"保存并设为频道画风"){model.save(store,apply:true){dismiss()}}
                        .disabled(model.issue != nil || store.protectedFile).buttonStyle(.borderedProminent)
                }
            }
        }.controlSize(.large)
    }
    var body:some View {
        VStack(spacing:14){
            header.disabled(deep.busy)
            if selection.tab==1 {
                DeepStylePane(deep:deep,store:store,model:model){selection.tab=2}
            }else if model.id.isEmpty || (selection.tab==0 && model.isPack) {welcome}
            else {editor}
            Divider()
            footer.disabled(deep.busy)
        }.padding(22).frame(width:940,height:665)
            .background(Color.white).foregroundStyle(ink).font(.system(size:13)).tint(accent)
            .disabled(model.working).environment(\.colorScheme,.light).interactiveDismissDisabled()
            .onAppear{
                if selection.tab==0 && model.isPack {selection.tab=2}
                if deep.apiModel.isEmpty {deep.apiModel=store.draft.engine=="api" ? store.draft.model : (store.draft.motionEngine=="api" ? store.draft.motionModel:"")}
                model.load(store.styleId)
            }
            .onChange(of:model.id){_,_ in
                if selection.tab != 1 {selection.tab=model.isPack ? 2:0}
                model.libraryInfo(store)
            }
            .sheet(item:$model.comparison){trial in
                PackTrialPane(trial:trial,close:{model.comparison=nil},publish:{model.publish(trial,store)})
            }
            .alert(item:$model.rollback){target in
                Alert(title:Text("恢复第 \(target.revision) 版创作包？"),
                      message:Text("回退会清除已保存但尚未发布的标杆镜草案，并舍弃当前未保存的修改。所有引用此包的频道从下批使用恢复后的内容，已开工的片子保持原样。"),
                      primaryButton:.destructive(Text("确认恢复")){model.restore(target,store)},secondaryButton:.cancel(Text("取消")))
            }
            .onChange(of:selection.tab){_,_ in model.player?.pause()}
            .onDisappear{deep.cancel();model.player?.pause()}
            .alert("放弃尚未保存的画风修改？",isPresented:$model.confirming) {
                Button("继续编辑",role:.cancel){model.resolve(false)}
                Button("放弃修改",role:.destructive){model.resolve(true)}
            }
    }
}
