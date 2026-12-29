import SwiftUI
import AVKit
import Speech
import UniformTypeIdentifiers

struct ReferenceResult: Identifiable {
    let id=UUID()
    let token:String, previewDigest:String, sheets:[URL], bytes:Int, excerpt:String, clip:URL?, clipBytes:Int
    var theme:JSON

    init?(_ object:JSON) {
        guard let token=object["token"] as? String,!token.isEmpty,let digest=object["previewDigest"] as? String,!digest.isEmpty,
              let raw=object["theme"] as? JSON,raw["schemaVersion"] as? Int==2,
              let paths=object["sheets"] as? [String],(2...4).contains(paths.count),
              let total=object["bytes"] as? Int,total>0 else{return nil}
        let root=Package.home.appendingPathComponent("Styles").path+"/"
        let urls=paths.compactMap(LocalMedia.file)
        guard urls.count==paths.count,urls.allSatisfy({$0.path.hasPrefix(root) && $0.pathExtension=="jpg" && NSImage(contentsOf:$0)?.isValid==true}),
              urls.reduce(0,{sum,url in sum + ((try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize) ?? 0)})==total else{return nil}
        self.token=token;previewDigest=digest;sheets=urls;bytes=total;theme=raw
        excerpt=(object["excerpt"] as? String) ?? ""
        clipBytes=object["clipBytes"] as? Int ?? 0
        if clipBytes>0 {
            guard let file=LocalMedia.file(object["clipPath"] as? String ?? ""),
                  file.path.hasPrefix(root),file.pathExtension=="mp4",
                  (try? file.resourceValues(forKeys:[.fileSizeKey]).fileSize)==clipBytes else{return nil}
            clip=file
        }else{clip=nil}
    }
}

struct ProbeItem:Identifiable {
    let id=UUID()
    let video:URL
    var subtitle:URL?
    var start="",end=""
    var wantClip=false
    var transcribe=false
    var result:ReferenceResult?
    func request() throws ->JSON {
        var payload:JSON=["path":video.path,"includeClip":wantClip]
        if let subtitle {payload["subtitle"]=subtitle.path}
        for (key,text) in [("start",start),("end",end)] where !text.clean.isEmpty {
            guard let x=Double(text.clean),x.isFinite,x>=0 else{throw Direct.Failure(info:"请填写有效的起止秒数。")}
            payload[key]=x
        }
        if let end=payload["end"] as? Double,end<=(payload["start"] as? Double ?? 0){
            throw Direct.Failure(info:"结束时间须晚于开始时间。")
        }
        return payload
    }
}

struct VisionConsent:Identifiable {
    let id=UUID()
    let item:UUID, result:ReferenceResult, engine:String, model:String, base:String, effort:String
    let includeExcerpt:Bool,includeClip:Bool
    var total:Int {result.bytes+(includeClip ? result.clipBytes:0)+(includeExcerpt ? result.excerpt.utf8.count:0)}
    var recipe:JSON {
        engine=="api" ? ["engine":"api","model":model,"apiBase":base] :
            ["engine":"agy","model":model,"effort":effort]
    }
    var request:JSON {
        ["op":"styleAnalyze","action":"enhance","token":result.token,"previewDigest":result.previewDigest,"confirmed":true,
         "includeExcerpt":includeExcerpt,"includeClip":includeClip,"recipe":recipe]
    }
}

final class DeepStyleModel:ObservableObject {
    @Published var items:[ProbeItem]=[]
    @Published var active:UUID?
    @Published private(set) var busy=false
    @Published var note=""
    @Published var engine="agy"
    @Published var apiModel=""
    @Published var agyModel=""
    @Published var effort=""
    @Published private(set) var askingForSpeech=false
    @Published var includeExcerpt=false
    @Published var includeClip=false
    @Published var hovering=false
    @Published var detail:URL?
    @Published var probeAlert=false
    @Published var expanded=false
    @Published var consent:VisionConsent?
    @Published var visual=true
    @Published var rhythm=true
    @Published var director=true
    @Published private(set) var detection:String?
    @Published private(set) var supports:Bool?
    private var epoch=UUID()
    var index:Int? {items.firstIndex{$0.id==active}}
    var current:ReferenceResult? {index.flatMap{items[$0].result}}
    var model:String {engine=="api" ? apiModel.clean:agyModel.clean}
    func endpoint(_ store:RecipeStore)->String {
        guard let service=store.draft.service else{return ""}
        return Direct.address(service,custom:store.draft.customApiBase) ?? ""
    }
    func tested(_ store:RecipeStore)->Bool {
        detection==endpoint(store)+"\n"+apiModel.clean
    }
    func ready(_ store:RecipeStore)->Bool {
        current != nil && (engine=="agy" || (engine=="api" && tested(store) && supports==true))
    }
    func select(_ id:UUID?) {
        guard !busy else{return}
        active=id;includeExcerpt=false;includeClip=false;consent=nil;note=""
    }
    func add(_ urls:[URL]) {
        guard !busy else{return}
        let keep=urls.filter{url in url.isFileURL && ["mp4","mov","m4v"].contains(url.pathExtension.lowercased())}
        guard !keep.isEmpty,keep.count==urls.count else{note="请添加 MP4、MOV 或 M4V 视频。";return}
        var fresh=[URL]()
        for url in keep where !items.contains(where:{$0.video==url}) && !fresh.contains(url){fresh.append(url)}
        guard !fresh.isEmpty else{note="这条视频已在列表中。";return}
        guard items.count+fresh.count<=3 else{note="每次可比较 1 至 3 条参考片。";return}
        items+=fresh.map{ProbeItem(video:$0)}
        select(items[items.count-fresh.count].id)
    }
    func remove() {
        guard !busy,let index else{return}
        items.remove(at:index);select(items.first?.id)
    }
    func pick() {
        let p=NSOpenPanel()
        p.allowedContentTypes=[.mpeg4Movie,.quickTimeMovie]+[UTType(filenameExtension:"m4v")].compactMap{$0}
        p.allowsMultipleSelection=true;p.canChooseDirectories=false;p.prompt="添加参考片"
        if p.runModal() == .OK {add(p.urls)}
    }
    func subtitle() {
        guard !busy,let index else{return}
        let p=NSOpenPanel()
        p.allowedContentTypes=["srt","vtt","txt"].compactMap{UTType(filenameExtension:$0)}
        p.prompt="读取本机字幕"
        if p.runModal() == .OK {items[index].subtitle=p.url;items[index].transcribe=false;items[index].result=nil}
    }
    func cancel(){
        guard busy else{return}
        epoch=UUID();busy=false;consent=nil
        Portal.cancelStyleAnalyze()
        note="已取消分析，保留已有的本机结果。"
    }
    private func submit(_ body:JSON, progress:String, done:@escaping(JSON)->Void) {
        guard !busy else{return}
        var request=body
        request["op"]="styleAnalyze"
        let ticket=UUID()
        epoch=ticket;note=progress;busy=true
        Portal.submit(request){[weak self] response in
            guard let self,self.epoch==ticket else{return}
            self.busy=false
            guard let result=response["value"] as? JSON else {
                self.note=response["error"] as? String ?? "未能完成分析，可以使用本机结果。"
                return
            }
            done(result)
        }
    }
    func measure(){
        guard !busy,!askingForSpeech,let index else{return}
        do{
            var package=try items[index].request()
            package["action"]="measure"
            package["transcribe"]=items[index].subtitle==nil && items[index].transcribe && SFSpeechRecognizer.authorizationStatus() == .authorized
            let owner=items[index].id
            submit(package,progress:"正在本机测量并整理网格图…"){ [weak self] response in
                guard let self,self.items.indices.contains(index),self.items[index].id==owner else{return}
                guard let result=ReferenceResult(response) else{
                    self.note="网格图或创作包校验未通过，请重新测量。";return
                }
                self.items[index].result=result
                self.includeExcerpt=false;self.includeClip=false
                self.note="本机测量完成。可直接编辑并保存，或先检查要发送的内容。"
            }
        }catch{note=error.localizedDescription}
    }
    func setTranscription(_ enabled:Bool){
        guard !busy,!askingForSpeech,let index,items[index].subtitle==nil else{return}
        if !enabled {items[index].transcribe=false;items[index].result=nil;return}
        let owner=items[index].id
        askingForSpeech=true
        SFSpeechRecognizer.requestAuthorization{[weak self] status in
            DispatchQueue.main.async{
                guard let self else{return}
                self.askingForSpeech=false
                guard let target=self.items.firstIndex(where:{$0.id==owner}) else{return}
                if status == .authorized {
                    self.items[target].transcribe=true
                    self.items[target].result=nil
                }else{
                    self.note="未获离线转写权限，仍可导入字幕或仅测画面。"
                }
            }
        }
    }
    func detect(_ store:RecipeStore,probe:Bool){
        guard !busy,!apiModel.clean.isEmpty,!endpoint(store).isEmpty else{note="请先选择直连服务并填写视觉模型 ID。";return}
        guard !probe || (tested(store) && supports==nil) else{return}
        let base=endpoint(store), id=apiModel.clean
        do {
            let recipe=try Direct.prepared(["engine":"api","model":id,"apiBase":base],includeMotion:false)
            detection=nil;supports=nil
            submit(["action":"capability","recipe":recipe,"probe":probe,"confirmed":true],
                   progress:probe ? "正在验证 16×16 纯色图…":"正在读取模型能力…"){[weak self] object in
                guard let self else{return}
                self.supports=object["vision"] as? Bool
                self.detection=base+"\n"+id
                self.note=object["message"] as? String ?? "检测完成。"
            }
        }catch{note=error.localizedDescription}
    }
    func review(_ store:RecipeStore) {
        guard !busy,ready(store),let active,let current else{return}
        consent=VisionConsent(item:active,result:current,engine:engine,model:model,base:engine=="api" ? endpoint(store):"",
                              effort:effort,includeExcerpt:includeExcerpt && !current.excerpt.isEmpty,
                              includeClip:includeClip && current.clip != nil && engine=="agy")
    }
    func send(_ approval:VisionConsent){
        guard !busy,let index,approval.id==consent?.id,items[index].id==approval.item,
              current?.id==approval.result.id else{return}
        consent=nil
        do {
            var request=approval.request
            if approval.engine=="api" {
                request["recipe"]=try Direct.prepared(approval.recipe,includeMotion:false)
            }
            submit(request,progress:"正在拆片学习，最多提交一次…"){[weak self] object in
                guard let self,self.items.indices.contains(index),self.items[index].id==approval.item else{return}
                if object["fallback"] as? Bool != true,let value=object["theme"] as? JSON,value["schemaVersion"] as? Int==2 {
                    self.items[index].result?.theme=value
                }
                self.note=object["note"] as? String ?? "已完成，可检查后存入共享创作库。"
            }
        }catch{note=error.localizedDescription}
    }
    // Work on a value copy. Comparing a secondary reference does not alter the primary.
    func combined(_ original:JSON) ->JSON? {
        guard var pack=current?.theme else{return nil}
        // A cache hit can reuse the original analysis ID after the shared pack has advanced.
        guard original["schemaVersion"] as? Int==2 else{return pack}
        let candidate=pack
        pack=original
        var fields:[String]=[]
        if visual {fields+=["baseWorld","palette","typography","layout"]}
        if rhythm {fields+=["motion","pacing"]}
        if director {fields+=["director","videoPromptPrefix","codeSceneHint"]}
        for key in fields {pack[key]=candidate[key]}
        return pack
    }
}

private func bytesLabel(_ n:Int)->String {ByteCountFormatter.string(fromByteCount:Int64(n),countStyle:.file)}
private func proportion(_ n:Any?)->String {
    guard let value=n as? NSNumber else{return "—"}
    return String(format:"%.0f%%",value.doubleValue*100)
}

struct AuthorizationPanel:View {
    private final class Playback:ObservableObject {
        @Published var player:AVPlayer?
        @Published var selected:URL?
    }
    let item:VisionConsent
    let decline:()->Void
    let confirm:()->Void
    @StateObject private var playback=Playback()
    var body:some View {
        VStack(alignment:.leading,spacing:13){
            Label("确认发送内容",systemImage:"lock.shield").font(.title2.bold())
            Text(item.engine=="agy" ? "Antigravity · agy CLI · "+(item.model.isEmpty ? "默认模型":item.model) :
                   item.base+" · "+item.model).fontWeight(.medium).textSelection(.enabled)
            Text("\(item.result.sheets.count) 张网格图 \(item.result.bytes) 字节  ·  素材合计 \(item.total) 字节  ·  仅 1 次分析请求，不自动重试。").foregroundStyle(muted)
            Text((item.includeExcerpt ? "台词 \(item.result.excerpt.utf8.count) 字节":"不发台词")+"   ·   "+(item.includeClip ? "静音切片 \(item.result.clipBytes) 字节":"不发切片")).font(.callout.weight(.medium))
            Text("画面可能包含人脸、字幕或其他隐私。请核对以下内容，确认可以交给所选服务。").font(.callout)
            ScrollView {
                VStack(alignment:.leading,spacing:10) {
                    Text("网格图 · 点击查看大图").font(.caption.weight(.medium))
                    HStack(alignment:.center,spacing:6){
                        ForEach(item.result.sheets,id:\.self){url in
                            if let image=NSImage(contentsOf:url) {
                                Image(nsImage:image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius:6))
                                    .onTapGesture{playback.selected=playback.selected==url ? nil:url}
                            }
                        }
                    }.frame(maxHeight:142)
                    if let url=playback.selected,let image=NSImage(contentsOf:url) {
                        Image(nsImage:image).resizable().scaledToFit().onTapGesture{playback.selected=nil}
                    }
                    if item.includeExcerpt {
                        Text("脱敏台词节选 · \(item.result.excerpt.utf8.count) 字节").bold()
                        Text(item.result.excerpt).fixedSize(horizontal:false,vertical:true).textSelection(.enabled)
                    }else{Text("不发送台词节选")}
                    if item.includeClip,let url=item.result.clip {
                        Text("压缩切片 · \(item.result.clipBytes) 字节").bold()
                        VideoPlayer(player:playback.player).frame(height:245)
                            .onAppear{playback.player=AVPlayer(url:url)}.onDisappear{playback.player?.pause()}
                    }else{Text("不发送视频切片")}
                }.padding(.trailing,8)
            }
            HStack {
                Text("仅附带匿名测量参数和分析要求。").foregroundStyle(muted)
                Spacer()
                Button("仅保留本机分析",action:decline).keyboardShortcut(.cancelAction)
                Button("确认发送一次",action:confirm).buttonStyle(.borderedProminent)
            }.controlSize(.large)
        }.padding(22).frame(width:735,height:610).foregroundStyle(ink).background(Color.white)
            .interactiveDismissDisabled()
    }
}

struct PackInsights:View {
    let theme:JSON
    let grammar:Binding<String>
    var compact=false
    private var metrics:JSON {theme["metrics"] as? JSON ?? [:]}
    private var meta:JSON {theme["analysisMeta"] as? JSON ?? [:]}
    private var typology:String {
        let display=["full_stage":"全屏","split_left":"分屏","top_bottom":"上下对照","media_overlay":"底图叠层","hero_data":"数字特写"]
        let layout=theme["layout"] as? JSON
        return ((layout?["allowed16x9"] as? [String]) ?? []).compactMap{display[$0]}.joined(separator:" · ")
    }
    private var material:String {
        ["apple_white_lab":"苹果白棚","editorial_paper":"编辑纸本","cinema_set":"电影片场","dark_cinema":"深蓝影院"][theme["baseWorld"] as? String ?? ""] ?? "自定义"
    }
    private var camera:JSON {metrics["cameraDistribution"] as? JSON ?? [:]}
    private var mix:JSON {(theme["pacing"] as? JSON)?["trackMix"] as? JSON ?? [:]}
    private func seconds(_ v:Any?)->String {
        guard let n=v as? NSNumber,n.doubleValue>0 else{return "—"}
        return String(format:"%.1f 秒",n.doubleValue)
    }
    private func card<Content:View>(_ title:String,_ icon:String,@ViewBuilder value:()->Content)->some View{
        VStack(alignment:.leading,spacing:compact ? 4:7){
            Label(title,systemImage:icon).fontWeight(.semibold).foregroundStyle(accent)
            value()
        }.padding(compact ? 8:12).frame(maxWidth:.infinity,alignment:.leading)
            .background(fog,in:RoundedRectangle(cornerRadius:10))
    }
    private var tracks:some View {
        let colors=[accent,Color.teal,Color.orange,Color.pink]
        let keys=["code","card","video","avatar"]
        let names=["代码动画","图文卡","云视频","数字人"]
        return HStack(spacing:8){
            ForEach(keys.indices,id:\.self){i in
                VStack(alignment:.leading,spacing:3){
                    Text(names[i]).font(.caption).foregroundStyle(muted)
                    Text(proportion(mix[keys[i]])).font(.system(.title3,design:.rounded).weight(.semibold))
                        .foregroundStyle(colors[i]).monospacedDigit()
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:compact ? 6:10){
            card("视觉基因","swatchpalette") {
                HStack {StylePaletteStrip(theme:theme);Text(material+" · "+(metrics["tone"] as? String ?? "自定义"))}
                Text(typology).foregroundStyle(muted).font(.caption)
            }
            card("剪辑与运镜节奏","film.stack"){
                Text("\(metrics["cuts"] as? Int ?? 0) 次切换   ·   镜头均长 \(seconds(metrics["averageShotSeconds"]))   ·   片头 \(seconds(metrics["hookCutSeconds"]))").monospacedDigit()
                Text("推拉 \(proportion(camera["zoom"]))   横摇 \(proportion(camera["pan"]))   竖摇 \(proportion(camera["tilt"]))   静止 \(proportion(camera["static"]))   人脸 \(proportion(metrics["faceRatio"]))")
                    .font(.caption).foregroundStyle(muted)
            }
            card("四轨配比建议","slider.horizontal.3"){tracks}
            card("导演视觉文法","text.alignleft"){
                TextField("描述主体、动势与视觉隐喻",text:grammar,axis:.vertical).lineLimit(2...5).textFieldStyle(.roundedBorder)
            }
            if let missing=meta["unknownFields"] as? [String],!missing.isEmpty {
                Text("有 \(missing.count) 项数据未可靠识别。未识别项不用于推断拍摄细节。").font(.caption).foregroundStyle(muted)
            }
        }
    }
}

struct DeepStylePane:View {
    @ObservedObject var deep:DeepStyleModel
    @ObservedObject var store:RecipeStore
    @ObservedObject var model:StyleCloneModel
    let edit:()->Void
    private var hasTarget:Bool {
        model.isPack
    }
    private var source:some View {
        VStack(alignment:.leading,spacing:8){
            Button(action:deep.pick){
                VStack(spacing:7){
                    if deep.items.isEmpty {
                        Image(systemName:"rectangle.stack.badge.plus").font(.title2)
                        Text("拖入或选择参考片").font(.headline)
                        Text("MP4 / MOV / M4V · 最多 3 条").font(.caption).foregroundStyle(muted)
                    }else{
                        Label("追加参考片 · \(deep.items.count) / 3",systemImage:"rectangle.stack.badge.plus").fontWeight(.medium)
                    }
                }.frame(maxWidth:.infinity).padding(deep.items.isEmpty ? 12:8).foregroundStyle(accent)
                    .background(accent.opacity(deep.hovering ? 0.12 : 0.04),in:RoundedRectangle(cornerRadius:10))
                    .overlay(RoundedRectangle(cornerRadius:10).stroke(accent.opacity(0.5),style:StrokeStyle(lineWidth:1,dash:[5,4])))
            }.buttonStyle(.plain).disabled(deep.items.count>=3)
                .dropDestination(for:URL.self){urls,_ in deep.add(urls);return true}isTargeted:{deep.hovering=$0}
            if let i=deep.index {
                HStack {
                    Picker("参考片",selection:Binding(get:{deep.active},set:{deep.select($0)})){
                        ForEach(deep.items){item in
                            Text((item.result==nil ? "":"✓  ")+item.video.lastPathComponent).tag(Optional(item.id))
                        }
                    }.labelsHidden().lineLimit(1)
                    Button(action:deep.remove){Image(systemName:"minus.circle")}.buttonStyle(.plain).help("从当前列表移除，不删除源文件")
                }
                HStack {
                    Text("采样区间").fixedSize()
                    TextField("起始秒",text:value(i,\.start))
                    Text("至").foregroundStyle(muted)
                    TextField("结束秒",text:value(i,\.end))
                }
                Text("留空自动取片头、中段和结尾，合计最多 150 秒。").font(.caption).foregroundStyle(muted)
                HStack {
                    Button(action:deep.subtitle){Label("导入字幕",systemImage:"captions.bubble")}
                    if let file=deep.items[i].subtitle {
                        Text(file.lastPathComponent).lineLimit(1)
                        Button{deep.items[i].subtitle=nil;deep.items[i].result=nil}label:{Image(systemName:"xmark.circle")}.buttonStyle(.plain)
                    }else{
                        Toggle("本机离线转写",isOn:Binding(get:{deep.index.map{deep.items[$0].transcribe} ?? false},set:deep.setTranscription))
                    }
                }
                Toggle("准备静音切片供 agy 选用",isOn:value(i,\.wantClip))
                Button(action:deep.measure){
                    Label(deep.current==nil ? "开始本机测量":"重新测量此片",systemImage:"waveform.path.ecg").frame(maxWidth:.infinity)
                }.buttonStyle(.borderedProminent).controlSize(.large)
            }
        }
    }
    private func value<T>(_ i:Int,_ path:WritableKeyPath<ProbeItem,T>)->Binding<T> {
        let previous=deep.items[i]
        return Binding(get:{(deep.items.first{$0.id==previous.id} ?? previous)[keyPath:path]},set:{v in
            guard let index=deep.items.firstIndex(where:{$0.id==previous.id}) else{return}
            deep.items[index][keyPath:path]=v;deep.items[index].result=nil
        })
    }
    private var capability:some View {
        VStack(alignment:.leading,spacing:8) {
            let base=deep.endpoint(store)
            Text(base.isEmpty ? "请先在设置中选择服务并保存密钥。":base).font(.caption).foregroundStyle(muted).textSelection(.enabled)
            TextField("直连视觉模型 ID",text:$deep.apiModel)
            HStack {
                Button("查询图像能力"){deep.detect(store,probe:false)}.disabled(deep.apiModel.clean.isEmpty || base.isEmpty)
                if deep.tested(store) {
                    if let ok=deep.supports {
                        Text(ok ? "支持图像输入":"不支持图像").foregroundStyle(ok ? accent:Color.red)
                    }else{
                        Button("用 16×16 纯色图验证"){deep.probeAlert=true}
                    }
                }
            }
        }
    }
    private var transport:some View {
        VStack(alignment:.leading,spacing:7){
            Text("可选 · 视觉模型增强").fontWeight(.semibold)
            Picker("增强方式",selection:$deep.engine){
                Text("agy CLI").tag("agy")
                Text("API 直连").tag("api")
                Text("仅本机").tag("local")
            }.pickerStyle(.segmented).labelsHidden()
            if deep.engine != "local" {
                if deep.engine=="api"{capability}
                else{
                    HStack{
                        TextField("默认模型，可填写 ID",text:$deep.agyModel)
                        Picker("推理档位",selection:$deep.effort){
                            Text("默认").tag("")
                            Text("低").tag("low");Text("中").tag("medium");Text("高").tag("high")
                        }.labelsHidden().frame(width:92)
                    }
                }
                if let r=deep.current {
                    if !r.excerpt.isEmpty {Toggle("附带脱敏台词节选",isOn:$deep.includeExcerpt)}
                    if deep.engine=="agy",r.clip != nil {Toggle("附带静音切片 · "+bytesLabel(r.clipBytes),isOn:$deep.includeClip)}
                }
                Button{deep.review(store)}label:{
                    Label("检查发送内容…",systemImage:"lock.shield").frame(maxWidth:.infinity)
                }.disabled(!deep.ready(store)).controlSize(.large)
                Text("使用 CLI 或 API 会外发画面，需要单独确认。").font(.caption).foregroundStyle(muted)
            }
        }
    }
    private func grammar(_ result:ReferenceResult)->Binding<String>{
        Binding(get:{(result.theme["director"] as? JSON)?["visualMetaphorStyle"] as? String ?? ""},set:{value in
            guard let i=deep.index, var item=deep.items[i].result,item.id==result.id else{return}
            var d=item.theme["director"] as? JSON ?? [:];d["visualMetaphorStyle"]=value
            item.theme["director"]=d;deep.items[i].result=item
        })
    }
    private func inputs(_ r:ReferenceResult)->some View {
        VStack(alignment:.leading,spacing:7) {
            HStack{
                Text("导演网格图").fontWeight(.semibold)
                Spacer()
                Text("\(r.sheets.count) 张 · \(bytesLabel(r.bytes)) · 点击放大").foregroundStyle(muted).font(.caption)
            }
            HStack(spacing:5) {
                ForEach(r.sheets,id:\.self){url in
                    if let image=NSImage(contentsOf:url) {
                        Image(nsImage:image).resizable().scaledToFit().clipShape(RoundedRectangle(cornerRadius:6))
                            .onTapGesture {deep.detail=url;deep.expanded=true}
                    }
                }
            }.frame(maxHeight:72)
        }
    }
    private func result(_ r:ReferenceResult)->some View {
        VStack(alignment:.leading,spacing:9){
            ScrollView{
                VStack(alignment:.leading,spacing:8){
                    inputs(r)
                    PackInsights(theme:r.theme,grammar:grammar(r),compact:true)
                }.padding(.trailing,8)
            }
            if hasTarget {
                HStack{
                    Text("合并到当前草稿").fontWeight(.medium)
                    Toggle("视觉",isOn:$deep.visual)
                    Toggle("节奏与轨道",isOn:$deep.rhythm)
                    Toggle("导演",isOn:$deep.director)
                }
                Text((model.theme["name"] as? String ?? "")+"  ·  仅替换勾选项，已有标杆镜保持不变。")
                    .foregroundStyle(muted).font(.caption)
            }
            HStack {
                if hasTarget {
                    Button("单独编辑这条") {model.replacing {model.adoptMeasurement(r.theme);edit()}}
                }
                Spacer()
                Button(hasTarget ? "合并选中项并编辑":"编辑创作包与试片"){
                    guard let theme=deep.combined(model.theme) else{return}
                    if hasTarget {model.adopt(theme);edit()}
                    else {model.replacing{model.adoptMeasurement(theme);edit()}}
                }.buttonStyle(.borderedProminent).disabled(hasTarget && !deep.visual && !deep.rhythm && !deep.director)
            }.controlSize(.large)
        }
    }
    private var blank:some View{
        VStack(spacing:16) {
            Image(systemName:"film.stack").font(.system(size:38,weight:.light)).foregroundStyle(accent)
            Text("一条参考片就能开始").font(.title2.bold())
            Text("测量构图、运镜和节奏，提取可编辑的创作方法。\n多条参考片逐条比较，由你决定合并哪些部分。")
                .multilineTextAlignment(.center).foregroundStyle(muted).lineSpacing(5)
        }.frame(maxWidth:.infinity,maxHeight:.infinity)
    }
    var body:some View{
        VStack(alignment:.leading,spacing:9){
            HStack(alignment:.top,spacing:20){
                ScrollView {
                    VStack(alignment:.leading,spacing:9){
                        source
                        if deep.current != nil {Divider();transport}
                    }.padding(14)
                }.frame(width:350).background(fog,in:RoundedRectangle(cornerRadius:12))
                if let r=deep.current {result(r)}else{blank}
            }.disabled(deep.busy || deep.askingForSpeech)
            HStack {
                if deep.busy {ProgressView().controlSize(.small)}
                Text(deep.note.isEmpty ? "网格图与测量结果先保存在本机。":deep.note).foregroundStyle(muted).lineLimit(2)
                Spacer()
                if deep.busy {Button("取消分析"){deep.cancel()}.keyboardShortcut(.cancelAction)}
            }.frame(minHeight:24)
        }
        .sheet(item:$deep.consent){ticket in
            AuthorizationPanel(item:ticket,decline:{deep.consent=nil},confirm:{deep.send(ticket)})
        }
        .sheet(isPresented:$deep.expanded){
            VStack {
                if let url=deep.detail,let image=NSImage(contentsOf:url){Image(nsImage:image).resizable().scaledToFit().frame(width:905)}
                Button("关闭大图"){deep.expanded=false}.keyboardShortcut(.cancelAction)
            }.padding()
        }
        .alert("验证此模型能否接收图片？",isPresented:$deep.probeAlert) {
            Button("取消",role:.cancel){}
            Button("发送一次纯色图"){deep.detect(store,probe:true)}
        } message:{
            Text("向 "+deep.endpoint(store)+" 的 "+deep.model+" 发送 1 张 16×16 纯色图。可能消耗少量额度，不会发送参考片内容。")
        }
    }
}
