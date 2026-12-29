import SwiftUI
import AppKit
import UniformTypeIdentifiers

private final class FeedbackVisibility:ObservableObject {
    @Published var presented=false
}

struct FeedbackButton:View {
    @ObservedObject var m:ChannelModel
    @StateObject private var visibility=FeedbackVisibility()
    var body:some View {
        Button {visibility.presented=true} label: {Label("记录发布数据",systemImage:"chart.bar")}
            .sheet(isPresented:$visibility.presented) {FeedbackSheet(m:m)}
    }
}

private struct Observation:Identifiable {
    var id="", filmId="", title="", platform="", externalId=""
    var hours=24
    var views="", completion="", hook="", ctr="", engagement=""
    var interactions=""
    init(film:String="") {filmId=film}
    init(_ row:JSON) {
        func string(_ key:String)->String {
            row[key] as? String ?? (row[key] as? NSNumber)?.stringValue ?? ""
        }
        id=string("id"); filmId=string("filmId"); title=string("title")
        platform=string("platform"); externalId=string("externalId")
        hours=row["windowHours"] as? Int ?? 24
        views=string("views"); completion=string("completionRate"); hook=string("hookRetention")
        ctr=string("ctr"); engagement=string("engagementRate")
        interactions=[("likes","赞"),("comments","评论"),("shares","分享")].compactMap {key,name in
            string(key).isEmpty ? nil : name+" "+string(key)
        }.joined(separator:" · ")
    }
    var data:JSON {
        ["recordId":id,"filmId":filmId,"title":title,"platform":platform,"externalId":externalId,"windowHours":hours,
         "views":views,"completionRate":completion,"hookRetention":hook,"ctr":ctr,"engagementRate":engagement]
    }
    var timeLabel:String {hours==168 ? "7 天":"\(hours) 小时"}
    var label:String {title.isEmpty ? externalId:title}
    var summary:String {
        [platform.isEmpty ? "未标注平台":platform,timeLabel,views.isEmpty ? "播放待补":views+" 播放",
         hook.isEmpty ? "":"留存 "+hook+"%"].filter{!$0.isEmpty}.joined(separator:" · ")
    }
}

private final class FeedbackModel:ObservableObject {
    @Published var form=Observation()
    @Published var records=[Observation]()
    @Published var insights:JSON=[:]
    @Published var routes=[JSON]()
    @Published var labels=[String]()
    @Published var working=false
    @Published var message=""
    @Published var warning=false
    @Published var confirm=false
    @Published var query=""
    @Published var routeId=""
}

struct FeedbackSheet:View {
    @ObservedObject var m:ChannelModel
    @Environment(\.dismiss) private var dismiss
    @StateObject private var ui=FeedbackModel()
    private var films:[Film] {
        m.files.filter{$0.channelId==m.recipes.channelId && ["approved","awaiting_human"].contains($0.state)}
    }
    static func availableRoutes(_ rows:[JSON],platform:String)->[JSON] {
        let name=platform.clean.lowercased()
        guard !name.isEmpty else{return []}
        return rows.filter { row in
            let names=["platform","label","slug"].compactMap{row[$0] as? String} + (row["aliases"] as? [String] ?? [])
            return names.contains{$0.clean.lowercased()==name}
        }
    }
    static func platformNames(routes:[JSON],labels:[String])->[String] {
        var seen=Set<String>()
        let detail=routes.compactMap{($0["label"] as? String) ?? ($0["platform"] as? String)}
        return (labels+detail).filter{!$0.clean.isEmpty && seen.insert($0.clean.lowercased()).inserted}
    }
    static func syncKey() throws -> String {
        guard let key=try Direct.monitorKey(interactive:true),!key.isEmpty else{
            throw Direct.Failure(info:"请先在设置中配置 TikHub 密钥。")
        }
        return key
    }
    private var available:[JSON] {
        Self.availableRoutes(ui.routes,platform:ui.form.platform)
    }
    private var route:String {
        available.first(where:{$0["id"] as? String==ui.routeId})?["id"] as? String ??
            available.first?["id"] as? String ?? ""
    }
    private var canSync:Bool {
        guard !route.isEmpty,!ui.form.externalId.isEmpty,let saved=ui.records.first(where:{$0.id==ui.form.id}) else{return false}
        return NSDictionary(dictionary:saved.data).isEqual(to:ui.form.data)
    }
    private var platforms:[String] {
        Self.platformNames(routes:ui.routes,labels:ui.labels)
    }
    private var mode:String {
        switch m.recipes.draft.feedbackMode {
        case "off":return "已关闭反哺"
        case "dashboard":return "仅看板统计"
        default:return "自动反哺选题与写稿"
        }
    }
    private func select(_ observation:Observation) {
        ui.form=observation
        ui.routeId=""
        ui.message=""
    }
    private func chooseFilm(_ id:String) {
        select(ui.records.first(where:{!id.isEmpty && $0.filmId==id}) ?? Observation(film:id))
    }
    private func failed(_ text:String) {
        ui.message=text
        ui.warning=true
    }
    private func submit(_ action:String,_ data:JSON=[:]) {
        guard !ui.working else{return}
        let channel=m.recipes.channelId
        var q=data
        q["op"]="feedback";q["action"]=action;q["channelId"]=channel
        if action=="sync" {
            guard canSync else{failed("请先绑定并保存该平台作品。");return}
            do {q["_monitorKey"]=try Self.syncKey()}
            catch {failed(error.localizedDescription);return}
            q["routeId"]=route;q["recordId"]=ui.form.id
        }
        ui.working=true;ui.warning=false
        ui.message=action=="sync" ? "正在查询公开指标…":"正在读取频道数据…"
        Portal.submit(q){reply in
            ui.working=false
            guard m.recipes.channelId==channel else{dismiss();return}
            guard let value=reply["value"] as? JSON else{
                failed(reply["error"] as? String ?? "读取失败，原记录已保留。");return
            }
            ui.records=(value["records"] as? [JSON] ?? []).map{Observation($0)}
            ui.insights=value["insights"] as? JSON ?? [:]
            ui.routes=value["detailRoutes"] as? [JSON] ?? []
            ui.labels=value["platformLabels"] as? [String] ?? []
            if let saved=ui.records.first(where:{$0.id==value["savedId"] as? String}) {
                select(saved)
            } else {
                chooseFilm(films.first(where:{$0.id==m.film?.id})?.id ?? "")
            }
            switch action {
            case "import":ui.message="已归档 \(value["imported"] as? Int ?? 0) 条记录。"
            case "save":ui.message="已保存到本频道。"
            case "sync":ui.message="已同步公开指标。"+ui.form.interactions
            default:ui.message=""
            }
        }
    }
    private func report() {
        let panel=NSOpenPanel()
        panel.allowedContentTypes=[.commaSeparatedText,.json,.plainText]
        panel.allowsMultipleSelection=false
        panel.message="选择 UTF-8 CSV 或 JSON，报表缺少平台或观察窗口时沿用左侧设置。"
        guard panel.runModal() == .OK,let file=panel.url else{return}
        guard file.isFileURL,!file.path.lowercased().contains("/library/application support/hourglass studio/"),
              WorkspacePath.resolved(file).path==file.path,
              let info=try? file.resourceValues(forKeys:[.fileSizeKey,.isRegularFileKey]),
              info.isRegularFile==true,let size=info.fileSize,size<=2*1024*1024,
              let text=try? String(contentsOf:file,encoding:.utf8) else {
            failed("请选择 2 MB 以内的 UTF-8 报表文件。");return
        }
        submit("import",["format":file.pathExtension.lowercased()=="json" ? "json":"csv","text":text,
                         "platform":ui.form.platform.clean,"windowHours":ui.form.hours])
    }
    private func field(_ name:String,_ value:Binding<String>,_ placeholder:String="0–100")->some View {
        VStack(alignment:.leading,spacing:5){
            Text(name).font(.system(size:12,weight:.medium)).foregroundStyle(muted)
            TextField(placeholder,text:value).textFieldStyle(.roundedBorder).accessibilityLabel(name)
        }
    }
    private var formView:some View {
        VStack(alignment:.leading,spacing:13){
            HStack {
                Text("作品与观察窗口").font(.headline)
                Spacer()
                Button("新增记录"){select(Observation(film:ui.form.filmId))}.buttonStyle(.link)
            }
            Picker("作品",selection:Binding(get:{ui.form.filmId},set:chooseFilm)) {
                Text("外部历史作品").tag("")
                ForEach(films){film in Text(film.title+" · "+film.label).tag(film.id)}
            }.labelsHidden().frame(maxWidth:.infinity)
            if ui.form.filmId.isEmpty {
                TextField("历史作品标题",text:$ui.form.title).textFieldStyle(.roundedBorder)
            }
            HStack(alignment:.bottom,spacing:6) {
                field("发布平台",$ui.form.platform,"自定义或选择")
                Menu {
                    ForEach(platforms,id:\.self){p in Button(p){ui.form.platform=p}}
                } label:{Image(systemName:"chevron.down")}
                    .menuStyle(.borderlessButton).menuIndicator(.hidden).frame(width:20)
                    .accessibilityLabel("选择平台")
                Picker("观察窗口",selection:$ui.form.hours) {
                    Text("24h").tag(24);Text("72h").tag(72);Text("7 天").tag(168)
                }.pickerStyle(.segmented).labelsHidden().frame(width:155)
            }
            field("外部作品 ID 或链接",$ui.form.externalId,
                  available.first(where:{$0["id"] as? String==route})?["queryParam"] as? String=="url"
                  ? "同步需填写完整的公开作品链接" : "选填，可用于匹配报表与同步公开指标")
            HStack {
                field("播放量",$ui.form.views,"次数")
                field("完播率 %",$ui.form.completion)
                field("开头留存率 %",$ui.form.hook)
            }
            HStack {
                field("点击率 %",$ui.form.ctr)
                field("互动率 %",$ui.form.engagement)
            }
            Text("指标均可选填。保存时，空白项保留已有数值。").font(.caption).foregroundStyle(muted)
            Spacer(minLength:0)
            if available.count>1 {
                Picker("只读路由",selection:Binding(get:{route},set:{ui.routeId=$0})) {
                    ForEach(available.indices,id:\.self){i in
                        Text(available[i]["id"] as? String ?? "").tag(available[i]["id"] as? String ?? "")
                    }
                }
            }
            HStack{
                Button("同步公开数据"){ui.confirm=true}.disabled(!canSync)
                    .help("请先保存外部作品 ID，并选择有公开统计接口的平台。")
                Spacer()
                Button("保存记录"){submit("save",["record":ui.form.data])}
                    .buttonStyle(.borderedProminent).tint(accent)
            }
        }.padding(18).frame(width:400).background(.white,in:RoundedRectangle(cornerRadius:14))
    }
    private func stat(_ name:String,_ key:String)->some View {
        let n=((ui.insights["medians"] as? JSON)?[key] as? NSNumber)?.doubleValue
        let text=n.map{key=="views" ? $0.formatted(.number.precision(.fractionLength(0...1))) : String(format:"%.1f%%",$0)} ?? "—"
        return VStack(alignment:.leading,spacing:5){
            Text(name).font(.caption).foregroundStyle(muted)
            Text(text).lineLimit(1).minimumScaleFactor(0.6).font(.system(size:19,weight:.semibold)).monospacedDigit()
        }.frame(maxWidth:.infinity,alignment:.leading)
    }
    private var dashboard:some View {
        let count=ui.insights["count"] as? Int ?? 0
        let guidance=ui.insights["writingGuidance"] as? String ?? ""
        let matches=ui.records.filter{ui.query.clean.isEmpty || ($0.label+" "+$0.platform+" "+$0.externalId).localizedCaseInsensitiveContains(ui.query.clean)}
        return VStack(alignment:.leading,spacing:12){
            HStack {
                Text("频道中位数").font(.headline)
                Spacer()
                Text("\(count) 条有效作品").foregroundStyle(accent)
            }
            HStack {
                stat("播放量","views");stat("完播率","completionRate");stat("开头留存","hookRetention")
            }
            ScrollView {
                Text(count<3 ? "积累 3 条有效作品后生成选题与写稿建议。同一作品多个窗口只计一次。" :
                    guidance.isEmpty ? "暂无需要调整的写稿节奏。":guidance)
                    .font(.system(size:12)).foregroundStyle(muted).lineSpacing(3)
                    .frame(maxWidth:.infinity,alignment:.leading)
            }.frame(height:68)
            Divider()
            HStack {
                Text("近期记录").font(.headline)
                Spacer()
                TextField("搜索作品、平台或 ID",text:$ui.query).textFieldStyle(.roundedBorder).frame(width:190)
            }
            if matches.isEmpty {
                VStack(spacing:9) {
                    Image(systemName:"chart.bar.doc.horizontal").font(.title2)
                    Text(ui.records.isEmpty ? "尚无记录，可补录或导入历史报表。":"没有匹配的记录。")
                }.foregroundStyle(muted).frame(maxWidth:.infinity,maxHeight:.infinity)
            } else {
                ScrollView {
                    LazyVStack(alignment:.leading,spacing:6) {
                        ForEach(matches) {entry in
                            Button {select(entry)} label: {
                                VStack(alignment:.leading,spacing:5){
                                    Text(entry.label).lineLimit(1).fontWeight(.medium)
                                    Text(entry.summary).lineLimit(1).font(.caption).foregroundStyle(muted)
                                    if !entry.interactions.isEmpty {
                                        Text(entry.interactions).lineLimit(1).font(.caption).foregroundStyle(muted)
                                    }
                                }.padding(10).frame(maxWidth:.infinity,alignment:.leading)
                                    .background(ui.form.id==entry.id ? accent.opacity(0.09):fog,in:RoundedRectangle(cornerRadius:9))
                            }.buttonStyle(.plain)
                        }
                    }
                }
            }
        }.padding(18).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
            .background(.white,in:RoundedRectangle(cornerRadius:14))
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                VStack(alignment:.leading,spacing:4){
                    Text("记录发布数据").font(.system(size:21,weight:.bold))
                    Text(m.recipes.channel+"  ·  "+mode).foregroundStyle(muted).lineLimit(1)
                }
                Spacer()
                Button {report()} label:{Label("导入 CSV / JSON",systemImage:"square.and.arrow.down")}
                    .help("UTF-8 报表缺少平台或观察窗口时，沿用左侧设置。")
                Button("完成"){dismiss()}.keyboardShortcut(.cancelAction)
            }
            HStack(alignment:.top,spacing:14){formView;dashboard}
            HStack(spacing:8) {
                if ui.working {ProgressView().controlSize(.small)}
                Text(ui.message.isEmpty ? "报表缺失的平台和观察窗口沿用左侧设置。同步仅读公开指标，不会发布视频。":ui.message)
                    .font(.caption).foregroundStyle(ui.warning ? Color.red:muted).lineLimit(2)
            }.frame(height:26,alignment:.leading)
        }.disabled(ui.working).padding(22).frame(width:900,height:610).foregroundStyle(ink).background(fog)
            .interactiveDismissDisabled(ui.working).onAppear{submit("list")}
            .alert("查询公开指标？",isPresented:$ui.confirm){
                Button("取消",role:.cancel){}
                Button("同步公开数据"){submit("sync")}
            } message:{
                Text("将通过 TikHub 的 "+route+" 查询此作品的播放与互动数据，可能消耗查询额度。")
            }
    }
}
