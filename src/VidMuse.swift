import SwiftUI

struct VidMuseItem:Identifiable, Equatable {
    let id:String
    let title:String
    init(_ id:String,_ title:String){self.id=id;self.title=title}
    var label:String{title==id ? id:title+" · "+id}
    static let videos=[
        Self("magi-2","MAGI-2 · 多镜头 / 参考生视频"),
        Self("seedance-2.6","Seedance 2.6 · 旗舰视频"),
        Self("seedance-2.5","Seedance 2.5 · 稳定视频"),
        Self("seedance-2.5-flash","Seedance 2.5 Flash · 快速"),
        Self("fal-ai/veo3.1","Veo 3.1"),
        Self("kling-v4.5-preview","Kling 4.5 Preview"),
        Self("kling-v4-text-and-frame-to-video","Kling 4.0"),
        Self("minimax/hailuo-h3","MiniMax-H3 (Hailuo)"),
        Self("muse-video-2.0","Muse Video 2.0"),
        Self("pixverse-v7","PixVerse V7"),
        Self("wan/wan3.0-video","Wan 3.0")
    ]
    static let images=[
        Self("nano-banana-3/text-to-image","Nano Banana 3"),
        Self("gemini-3-pro-image-preview/text-to-image","Nano Banana Pro"),
        Self("nano-banana-2.1/text-to-image","Nano Banana 2.1"),
        Self("bytedance/seedream/v5.5","Seedream 5.5"),
        Self("minimax/h3-image","MiniMax H3 Image"),
        Self("qwen-image-3/text-to-image","Qwen Image 3"),
        Self("gpt-image-2.6/sunburst/text-to-image","GPT Image 2.6 Sunburst"),
        Self("fal-ai/flux-2-pro","Flux.2-Pro"),
        Self("muse-image-2/text-to-image","Muse Image 2")
    ]
    static func parse(_ rows:[JSON],type:String)->[Self]{
        var result=[Self](),seen=Set<String>()
        for row in rows where row["type"] as? String==type {
            guard let id=row["name"] as? String,
                  id.range(of:#"^[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,159}\z"#,options:.regularExpression) != nil,
                  seen.insert(id).inserted else{continue}
            let name=(row["displayName"] as? String ?? "").clean
            result.append(Self(id,name.isEmpty || name.rangeOfCharacter(from:.controlCharacters) != nil ? id:String(name.prefix(100))))
        }
        return result
    }
}

// Volatile session and selection menus share one cancelable, foreground-only VidMuse operation.
final class VidMuseConnection:ObservableObject {
    static let shared=VidMuseConnection()
    @Published private(set) var videos=[VidMuseItem]()
    @Published private(set) var images=[VidMuseItem]()
    @Published private(set) var status="尚未检查登录状态"
    @Published private(set) var ready=false
    @Published private(set) var operation=""
    @Published private(set) var note=""
    private var ticket=UUID()
    private var loaded=false
    var busy:Bool{!operation.isEmpty}
    private func apply(_ data:[JSON]){
        videos=VidMuseItem.parse(data,type:"video")
        images=VidMuseItem.parse(data,type:"image")
        loaded=true
    }
    func load(root:URL=Package.home){
        guard !loaded else{return}
        let url=root.appendingPathComponent("Catalogs/vidmuse-models.json")
        guard WorkspacePath.resolved(url).path==url.path,
              let bytes=try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize,bytes<=16_000_000,
              let data=try? ProfileBook.read(url),let list=try? JSONSerialization.jsonObject(with:data) as? [JSON] else{return}
        apply(list)
    }
    func start(_ action:String) {
        guard !busy else{return}
        switch action{
        case "vidmuseLogin":note="请在浏览器授权。等待上限 120 秒，可随时取消。"
        case "vidmuseCatalog":note="正在同步可用模型…"
        case "vidmuseStatus":note="正在查询账号与积分…"
        default:return
        }
        operation=action
        ticket=UUID()
        let pending=ticket
        Portal.connectVidMuse(["op":action]){[weak self] reply in
            guard let self,self.ticket==pending else{return}
            self.operation=""
            self.accept(reply,action:action)
        }
    }
    func accept(_ reply:JSON,action:String) {
        guard let value=reply["value"] as? JSON else{
            if action != "vidmuseCatalog" {status="登录状态待确认";ready=false}
            note=reply["error"] as? String ?? "连接失败，请稍后重试。"
            return
        }
        if let rows=value["models"] as? [JSON] {apply(rows)}
        if action=="vidmuseCatalog" {
            note=value["message"] as? String ?? "已刷新模型目录。"
        } else {
            ready=value["state"] as? String=="ready"
            status=value["message"] as? String ?? (ready ? "VidMuse 已登录":"请检查登录状态")
            note=""
        }
    }
    func cancel(){
        guard busy else{return}
        if operation=="vidmuseLogin"{status="请重新检查登录状态";ready=false}
        ticket=UUID()
        Portal.cancelVidMuse()
        operation="";note="已取消等待。"
    }
}

struct VidMusePanel:View{
    var disabled=false
    @ObservedObject private var link=VidMuseConnection.shared
    var body:some View{
        VStack(alignment:.leading,spacing:9){
            Text("画面生产 · VidMuse").font(.headline)
            Label(link.status,systemImage:link.ready ? "checkmark.circle.fill":"person.crop.circle")
                .font(.caption).foregroundStyle(link.ready ? Color.green:muted)
            if link.busy {
                HStack{ProgressView().controlSize(.small);Button("取消等待"){link.cancel()}}
            }else{
                HStack{
                    Button("登录 / 切换 VidMuse 账号"){link.start("vidmuseLogin")}.buttonStyle(.borderedProminent)
                    Button("检查登录状态"){link.start("vidmuseStatus")}
                    Button("同步模型目录"){link.start("vidmuseCatalog")}
                }.disabled(disabled)
            }
            if !link.note.isEmpty{Text(link.note).font(.caption).fixedSize(horizontal:false,vertical:true)}
            Text("在线目录含 \(link.videos.count) 个视频模型和 \(link.images.count) 个生图模型。同步不消耗积分。")
                .font(.caption).foregroundStyle(muted)
        }.onAppear{link.load()}
    }
}

struct VidMuseSelection:View{
    @Binding var model:String
    let video:Bool
    var canvas=false
    @ObservedObject private var link=VidMuseConnection.shared
    private var title:String{video ? "视频模型 (VidMuse)":"首帧模型 (VidMuse)"}
    private var online:[VidMuseItem]{video ? link.videos:link.images}
    private var preset:[VidMuseItem]{video ? VidMuseItem.videos:VidMuseItem.images}
    private var empty:String{canvas ? "沿用频道配方":(video ? "不使用 AI 视频 · 仅白棚 / 代码 / 数字人":"不使用首帧生图 · 直接文生视频")}
    var body:some View{
        VStack(alignment:.leading,spacing:4){
            HStack(spacing:6){
                if !canvas{Text(title).font(.caption).foregroundStyle(muted).fixedSize()}
                TextField(canvas ? "模型 ID · 留空沿用配方":"模型 ID · 可留空",text:$model).accessibilityLabel(title)
                Menu{
                    Button(empty){model=""}
                    Section("内置精选"){
                        ForEach(preset){item in Button(item.label){model=item.id}}
                    }
                    if !online.isEmpty{
                        Menu("在线目录 · \(online.count) 个"){
                            ForEach(online){item in Button(item.label){model=item.id}}
                        }
                    }
                    Divider()
                    Button("刷新 VidMuse 模型目录"){link.start("vidmuseCatalog")}.disabled(link.busy)
                }label:{Image(systemName:"chevron.up.chevron.down")}
                    .menuIndicator(.hidden).fixedSize().help(title+" · 选择或刷新").accessibilityLabel(title+"列表")
            }
            if (canvas || video) && !link.note.isEmpty {Text(link.note).font(.caption).foregroundStyle(muted)}
        }.onAppear{link.load()}
    }
}

struct TextModelChoices:View{
    @Binding var model:String
    let engine:String
    let service:String?
    static func suggestions(engine:String,service:String?)->[String]{
        let target=engine=="api" ? (service ?? ""):engine
        switch target{
        case "codex","OpenAI":return ["gpt-4.1","gpt-4o","o4-mini","gpt-5"]
        case "DeepSeek":return ["deepseek-chat","deepseek-reasoner"]
        case "gemini","Gemini":return ["gemini-2.5-pro","gemini-2.5-flash"]
        case "claude":return ["sonnet","opus","haiku"]
        case "mcode":return ["MiniMax-M2.5","MiniMax-M2.1"]
        case "agy":return ["gemini-2.5-pro","gemini-2.5-flash"]
        case "opencode","OpenRouter":return ["openai/gpt-4.1","openai/gpt-4o","deepseek/deepseek-chat","google/gemini-2.5-pro","anthropic/claude-sonnet-4"]
        default:return ["gpt-4.1","gpt-4o","o4-mini","deepseek-chat","deepseek-reasoner","gemini-2.5-pro","gemini-2.5-flash"]
        }
    }
    var body:some View{
        Menu{
            Section("常用模型 ID"){
                ForEach(Self.suggestions(engine:engine,service:service),id:\.self){id in Button(id){model=id}}
            }
            Button("清空模型 ID"){model=""}
        }label:{Image(systemName:"chevron.up.chevron.down")}
            .menuIndicator(.hidden).fixedSize().help("选用常用模型 ID").accessibilityLabel("常用模型 ID")
    }
}
