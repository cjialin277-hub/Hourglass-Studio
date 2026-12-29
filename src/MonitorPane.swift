import SwiftUI
import UniformTypeIdentifiers

private extension Dictionary where Key==String, Value==Any {
    func text(_ key:String)->String {self[key] as? String ?? ""}
    func timestamp(_ key:String)->Double {(self[key] as? NSNumber)?.doubleValue ?? 0}
    func names(_ key:String)->String {(self[key] as? [String] ?? []).joined(separator:"，")}
    func jsonText(_ key:String)->String {
        guard let dict=self[key] as? JSON,!dict.isEmpty,
              let data=try? JSONSerialization.data(withJSONObject:dict,options:[.sortedKeys,.withoutEscapingSlashes]) else{return ""}
        return String(decoding:data,as:UTF8.self)
    }
}

final class MonitorModel:ObservableObject {
    @Published private(set) var routes=[JSON]()
    @Published private(set) var sources=[JSON]()
    @Published private(set) var items=[JSON]()
    @Published private(set) var synced=[JSON]()
    @Published private(set) var today=0
    @Published private(set) var working=false
    @Published private(set) var dailyCap=50
    @Published private(set) var channelCap=50
    @Published private(set) var dailyUsed=0
    @Published private(set) var channelUsed=0
    @Published var presenting=false
    @Published var note=""
    private weak var owner:ChannelModel?
    private var timer:Timer?
    private var epoch=0
    private var refreshPending=false
    private var lastDay=Date()
    private var channel=""
    var enabled:[JSON] {sources.filter{$0["enabled"] as? Bool==true}}
    var subscriptions:[JSON] {routes.filter{$0.text("mode") != "detail"}}
    var summary:String {
        let live=enabled
        return "监控中 \(live.count) 源 · 覆盖 \(Set(live.map{$0.text("platform")}).count) 平台 · 今日入池 \(today) 题"
    }
    deinit {timer?.invalidate()}
    func attach(_ m:ChannelModel) {
        timer?.invalidate()
        owner=m;epoch+=1;channel=m.recipes.channelId
        sources=[];items=[];synced=[];today=0
        dailyCap=50;channelCap=50;dailyUsed=0;channelUsed=0
        working=false;refreshPending=false;note="";presenting=false
        refresh()
        timer=Timer.scheduledTimer(withTimeInterval:60,repeats:true){[weak self] _ in self?.tick()}
    }
    func refresh(){
        // A completed poll may be observed while a previous status read is still in flight.
        if working {refreshPending=true;return}
        refreshPending=false
        perform("status")
    }
    private func eligible(_ force:Bool,_ id:String?)->[JSON] {
        let now=Date().timeIntervalSince1970
        return enabled.filter {row in
            (id==nil || id==row.text("id")) && row.timestamp("cooldownUntil")<=now &&
            (force || row.timestamp("nextCheckAt")<=now)
        }
    }
    func needsKey(force:Bool,id:String?=nil)->Bool {
        eligible(force,id).contains{$0.text("provider")=="tikhub"}
    }
    func tick(){
        guard owner?.busy==false,!working else{return}
        if !eligible(false,nil).isEmpty {poll(force:false,interactive:false)}
        else if routes.isEmpty || !Calendar.current.isDateInToday(lastDay){refresh()}
    }
    func poll(force:Bool,id:String?=nil,interactive:Bool=true){
        var payload:JSON=["force":force]
        payload["id"]=id
        perform("poll",payload,interactive:interactive)
    }
    func perform(_ action:String,_ payload:JSON=[:],interactive:Bool=true,completion:(()->Void)?=nil){
        guard let m=owner,!working,m.recipes.channelId==channel else{return}
        if m.busy && action != "status" {note="制作期间已暂停巡检。";return}
        working=true
        note=["poll":"正在巡检…","sync":"正在读取路由目录…","status":"正在读取监控源…"][action] ?? "正在更新…"
        let version=epoch
        var request=payload
        request["op"]="monitor";request["action"]=action;request["channelId"]=channel
        request.removeValue(forKey:"_tikhubKey")
        var accessNote=""
        if action=="poll" {
            let due=eligible(payload["force"] as? Bool ?? false,payload["id"] as? String)
            if due.contains(where:{$0.text("provider")=="tikhub"}) {
                do {
                    guard let key=try Direct.monitorKey(interactive:interactive) else{
                        throw Direct.Failure(info:"请先在设置中保存 TikHub 密钥。")
                    }
                    request["_tikhubKey"]=key
                }catch{
                    accessNote=error.localizedDescription
                    if interactive && !presenting {m.message=accessNote}
                    guard due.contains(where:{$0.text("provider")=="free_rss"}) else{
                        working=false;note=accessNote;return
                    }
                    request["freeOnly"]=true
                }
            }
        }
        Portal.submit(request){[weak self,weak m] reply in
            guard let self,let m,self.epoch==version,m.recipes.channelId==self.channel else{return}
            self.working=false
            defer{if self.refreshPending && !self.working {self.refresh()}}
            guard let v=reply["value"] as? JSON else{
                self.note=reply["error"] as? String ?? "未能读取监控源。"
                return
            }
            self.receive(v,action)
            if !accessNote.isEmpty {self.note=accessNote+" 本次只巡检免费源。"}
            if action=="poll" || action=="enqueue" {m.mergeMonitor()}
            completion?()
        }
    }
    private func receive(_ v:JSON,_ action:String) {
        let before=today
        routes=v["routes"] as? [JSON] ?? []
        sources=(v["sources"] as? [JSON] ?? []).filter{$0.text("channelId")==channel}
        items=(v["items"] as? [JSON] ?? []).filter{$0.text("channelId")==channel}
        today=v["today"] as? Int ?? 0
        dailyCap=v["dailyCap"] as? Int ?? 50;channelCap=v["channelCap"] as? Int ?? 50
        dailyUsed=v["dailyUsed"] as? Int ?? 0;channelUsed=v["channelUsed"] as? Int ?? 0
        lastDay=Date()
        switch action {
        case "poll":
            let paused=sources.filter{($0["failures"] as? Int ?? 0)>0}.count
            note="巡检结束，本次入池 \(max(0,today-before)) 题。"+(paused==0 ? "":"\(paused) 个源需关注，请查看来源状态。")
        case "sync":
            synced=v["synced"] as? [JSON] ?? []
            note="读取到 \(synced.count) 条接口候选，选中后可编辑并注册。"
        case "route":note="已注册接口，可在自定义平台下选择。详情接口仅供数据回流。"
        case "save":note="监控源已保存。"
        case "import132":note="订阅备份已导入，新增监控源尚未启动。请逐项核对后启用。"
        case "remove":note="已移除监控源，选题池保留原有条目。"
        case "enqueue":note="已核对选题池，已有题目自动跳过。"
        case "caps":note="每日请求上限已更新。"
        default:note=""
        }
    }
}

struct MonitorSummary:View {
    @ObservedObject var m:ChannelModel
    @ObservedObject private var monitor:MonitorModel
    init(m:ChannelModel){self.m=m;self.monitor=m.monitor}
    var body:some View {
        HStack(spacing:8){
            Image(systemName:"antenna.radiowaves.left.and.right").foregroundStyle(accent)
            Text(monitor.summary).lineLimit(1).minimumScaleFactor(0.78)
            Spacer(minLength:0)
            if monitor.working {ProgressView().controlSize(.small)}
            Button("立即巡检"){monitor.poll(force:true)}
                .disabled(monitor.working || monitor.enabled.isEmpty || m.busy)
            Button("管理监控源"){monitor.presenting=true}.disabled(m.busy)
        }.font(.system(size:12)).foregroundStyle(ink).controlSize(.small)
            .help(monitor.note.isEmpty ? "监控订阅":monitor.note)
            .sheet(isPresented:$monitor.presenting){MonitorPane(m:m)}
    }
}

private func monitorObject(_ input:String,_ name:String)throws->JSON {
    if input.clean.isEmpty{return [:]}
    guard let value=try? JSONSerialization.jsonObject(with:Data(input.utf8)) as? JSON else{
        throw Direct.Failure(info:name+"需要填写 JSON 对象。")
    }
    return value
}

private final class Subscription:ObservableObject {
    @Published var id=""
    @Published var label=""
    @Published var routeId=""
    @Published var query=""
    @Published var extra=""
    @Published var include=""
    @Published var exclude=""
    @Published var interval="30"
    @Published var enabled=true
    @Published var auto=true
    @Published var remove=false
    func load(_ row:JSON=[:],fallback:String=""){
        id=row.text("id");label=row.text("label")
        routeId=row.text("routeId").isEmpty ? fallback:row.text("routeId")
        query=row.text("query");extra=row.jsonText("extraOverrides")
        include=row.names("includeKeywords");exclude=row.names("excludeKeywords")
        interval=String(row["intervalMinutes"] as? Int ?? 30)
        enabled=row["enabled"] as? Bool ?? true;auto=row["autoEnqueue"] as? Bool ?? true
    }
    func choose(_ route:JSON){
        guard routeId != route.text("routeId") else{return}
        routeId=route.text("routeId");query="";extra=""
    }
    func save(_ monitor:MonitorModel,_ route:JSON){
        guard !route.isEmpty else{monitor.note="请选择平台和监控方式。";return}
        guard let minutes=Int(interval.clean),(1...10080).contains(minutes) else{
            monitor.note="巡检间隔需为 1 至 10080 分钟。";return
        }
        let required = !route.text("queryParam").isEmpty
        guard !required || !query.clean.isEmpty else{monitor.note="请填写该接口的查询内容。";return}
        func terms(_ text:String)->[String]{
            text.components(separatedBy:CharacterSet.newlines.union(CharacterSet(charactersIn:"，,、")))
                .map(\.clean).filter{!$0.isEmpty}
        }
        do {
            var source:JSON=["routeId":route.text("routeId"),"label":label.clean,
                             "enabled":enabled,"autoEnqueue":auto,"intervalMinutes":minutes,
                             "query":required ? query.clean:"","includeKeywords":terms(include),
                             "excludeKeywords":terms(exclude),"extraOverrides":try monitorObject(extra,"附加参数")]
            if !id.isEmpty {source["id"]=id}
            let old=Set(monitor.sources.map{$0.text("id")})
            monitor.perform("save",["source":source]){
                if let row=monitor.sources.first(where:{self.id.isEmpty ? !old.contains($0.text("id")):$0.text("id")==self.id}){
                    self.load(row)
                }
            }
        }catch{monitor.note=error.localizedDescription}
    }
}

private struct SourceEditor:View {
    @ObservedObject var monitor:MonitorModel
    @ObservedObject var form:Subscription
    var addRoute:()->Void
    private var choices:[JSON]{monitor.subscriptions}
    private var current:JSON {
        if form.routeId.isEmpty{return choices.first ?? [:]}
        return choices.first{$0.text("routeId")==form.routeId} ?? [:]
    }
    private var groups:[String] {
        let present=Set(choices.map{$0.text("group")})
        let primary=["免费","国内","海外","自定义"]
        return primary.filter{present.contains($0)} + present.subtracting(primary).sorted()
    }
    private func platforms(_ group:String)->[JSON] {
        var seen=Set<String>()
        return choices.filter{$0.text("group")==group && seen.insert($0.text("platform")).inserted}
    }
    private var modes:[JSON] {
        choices.filter{$0.text("platform")==current.text("platform") && $0.text("group")==current.text("group")}
    }
    private var picker:some View {
        HStack {
            Menu {
                ForEach(groups,id:\.self){group in
                    Section(group=="免费" ? "免费直连":group+"平台") {
                        ForEach(platforms(group).indices,id:\.self){i in
                            let r=platforms(group)[i]
                            Button(r.text("platformLabel")){form.choose(r)}
                        }
                    }
                }
                Divider()
                Button("＋ 自定义 TikHub 接口"){addRoute()}
            } label:{
                Text(current.isEmpty ? "选择平台":current.text("group")+"  ·  "+current.text("platformLabel"))
            }.frame(maxWidth:.infinity)
            if !current.isEmpty {
                Picker("方式",selection:Binding(get:{current.text("routeId")},set:{id in
                    if let selected=modes.first(where:{$0.text("routeId")==id}){form.choose(selected)}
                })){
                    ForEach(modes.indices,id:\.self){i in
                        Text(modes[i].text("modeLabel")).tag(modes[i].text("routeId"))
                    }
                }.frame(width:211)
            }
        }
    }
    private func time(_ epoch:Double)->String {
        guard epoch>0 else{return "尚未巡检"}
        return Date(timeIntervalSince1970:epoch).formatted(.dateTime.month().day().hour().minute())
    }
    private func import132(){
        let picker=NSOpenPanel()
        picker.canChooseDirectories=false
        picker.allowsMultipleSelection=false
        picker.allowedContentTypes=[.propertyList,.json]
        picker.message="选择 132 订阅备份。仅导入到当前频道，新导入的订阅保持暂停。"
        picker.prompt="导入订阅"
        guard picker.runModal() == .OK,let url=picker.url else{return}
        let existing=Set(monitor.sources.map{$0.text("id")})
        monitor.perform("import132",["path":url.path]){
            let added=monitor.sources.filter{!existing.contains($0.text("id"))}
            if let first=added.first {form.load(first)}
            monitor.note=added.isEmpty ? "已核对 132 订阅备份，没有新增监控源。":"已导入 \(added.count) 个订阅，尚未启动。请核对后逐项启用。"
        }
    }
    private func sourceRow(_ row:JSON)->some View {
        let on=row["enabled"] as? Bool==true
        let title=row.text("label").isEmpty ? row.text("query"):row.text("label")
        let focus=row.text("id")==form.id
        let route=choices.first{$0.text("routeId")==row.text("routeId")}
        let platform=route?.text("platformLabel") ?? row.text("platform")
        let bad=(row["failures"] as? Int ?? 0)>0 || row.timestamp("cooldownUntil")>Date().timeIntervalSince1970
        return Button {form.load(row)} label:{
            VStack(alignment:.leading,spacing:6){
                HStack {
                    Circle().fill(!on ? muted:bad ? Color.orange:Color.green).frame(width:7,height:7)
                    Text(title.isEmpty ? platform:title).lineLimit(1).fontWeight(.semibold)
                    Spacer()
                    Text(!on ? "暂停":row["autoEnqueue"] as? Bool==true ? "自动入池":"手动挑选")
                        .font(.caption).foregroundStyle(muted)
                }
                Text(platform+"  ·  "+(route?.text("modeLabel") ?? "")+"  ·  每 \(row["intervalMinutes"] as? Int ?? 30) 分钟")
                    .font(.caption).foregroundStyle(muted).lineLimit(1)
                Text(row.text("status").isEmpty ? "等待首次巡检":row.text("status")).lineLimit(2)
                    .foregroundStyle(bad ? Color.orange:focus ? accent:muted).font(.caption)
            }.padding(12).frame(maxWidth:.infinity,alignment:.leading)
                .background(focus ? accent.opacity(0.10):Color.white,in:RoundedRectangle(cornerRadius:9))
                .overlay(RoundedRectangle(cornerRadius:9).stroke(focus ? accent.opacity(0.4):rule))
        }.buttonStyle(.plain).help(row.text("status"))
    }
    private var sidebar:some View {
        VStack(spacing:11){
            HStack{
                Text("已订阅  \(monitor.sources.count)").font(.headline)
                Spacer()
                Button {form.load(fallback:choices.first?.text("routeId") ?? "")} label:{
                    Label("新增",systemImage:"plus")
                }
            }
            ScrollView {
                LazyVStack(alignment:.leading,spacing:8){
                    ForEach(monitor.sources.indices,id:\.self){i in sourceRow(monitor.sources[i])}
                    if monitor.sources.isEmpty{
                        Text("从右侧添加第一个监控源。免费订阅无需密钥。").foregroundStyle(muted)
                            .fixedSize(horizontal:false,vertical:true)
                    }
                }.padding(.horizontal,1)
            }
            Button {import132()} label:{Label("导入 132 订阅备份",systemImage:"square.and.arrow.down")}
                .help("从 plist 或 JSON 文件导入，保持暂停")
        }.padding(14).frame(width:310).background(fog,in:RoundedRectangle(cornerRadius:12))
    }
    private var fields:some View {
        Grid(alignment:.leading,horizontalSpacing:15,verticalSpacing:12){
            GridRow {Text("平台");picker}
            GridRow {
                Text("查询内容")
                if current.text("queryParam").isEmpty {
                    Text(current.isEmpty ? "选择平台后填写查询内容。":"此接口无需输入查询内容。").foregroundStyle(muted)
                }else{
                    TextField(current.text("placeholder"),text:$form.query)
                }
            }
            GridRow {Text("订阅名称");TextField("可选，便于识别多个来源",text:$form.label)}
            GridRow {Text("包含词");TextField("留空接收全部，多个词用逗号分隔",text:$form.include)}
            GridRow {Text("排除词");TextField("例如 直播回放，招聘",text:$form.exclude)}
            GridRow {
                Text("巡检间隔")
                HStack {
                    TextField("30",text:$form.interval).frame(width:68)
                    Text("分钟").foregroundStyle(muted)
                    Spacer()
                    Toggle("启用监控",isOn:$form.enabled)
                    Toggle("自动入池",isOn:$form.auto)
                }
            }
            if current.text("provider")=="tikhub" {
                GridRow {Text("附加参数");TextField("可选，JSON 对象覆盖接口默认值",text:$form.extra,axis:.vertical).lineLimit(1...3)}
            }
        }.textFieldStyle(.roundedBorder)
    }
    private var status:some View {
        VStack(alignment:.leading,spacing:5){
            if let row=monitor.sources.first(where:{$0.text("id")==form.id}){
                Text(row.text("status").isEmpty ? "等待巡检":row.text("status")).fixedSize(horizontal:false,vertical:true)
                HStack{
                    Text("上次  "+time(row.timestamp("lastCheckedAt")))
                    let cooldown=row.timestamp("cooldownUntil")
                    if cooldown>Date().timeIntervalSince1970 {Text("冷却至  "+time(cooldown))}
                    else if row["enabled"] as? Bool==true && row.timestamp("nextCheckAt")>0{
                        Text("下次  "+time(row.timestamp("nextCheckAt")))
                    }
                }.foregroundStyle(muted)
            }
        }.font(.caption)
    }
    private var details:some View {
        VStack(alignment:.leading,spacing:15){
            HStack {
                Text(form.id.isEmpty ? "添加监控源":"编辑监控源").font(.headline)
                Spacer()
                if current.text("provider")=="tikhub" {
                    Label("TikHub · 请求可能计费",systemImage:"key").font(.caption).foregroundStyle(muted)
                }else if !current.isEmpty {
                    Label("免费直连",systemImage:"checkmark.circle").font(.caption).foregroundStyle(accent)
                }
            }
            ScrollView{
                VStack(alignment:.leading,spacing:14){
                    fields
                    Text(form.auto ? "符合筛选条件的新题会自动加入当前频道选题池。":"新题保留在「候选题」，可以逐条挑选入池。")
                        .font(.caption).foregroundStyle(muted)
                    Divider()
                    status
                }.padding(3).frame(maxWidth:.infinity,alignment:.leading)
            }
            HStack {
                if !form.id.isEmpty {
                    Button("移除监控源"){form.remove=true}.foregroundStyle(.red)
                    Button("巡检此源"){monitor.poll(force:true,id:form.id)}
                        .disabled(!monitor.enabled.contains{$0.text("id")==form.id})
                        .help("使用已保存的配置巡检")
                }
                Spacer()
                Button(form.id.isEmpty ? "添加监控源":"保存修改"){form.save(monitor,current)}
                    .buttonStyle(.borderedProminent).disabled(current.isEmpty)
            }.controlSize(.large)
        }.padding(.vertical,10)
    }
    var body:some View{
        HStack(alignment:.top,spacing:24){sidebar;details}
            .alert("移除这个监控源？",isPresented:$form.remove){
                Button("保留",role:.cancel){}
                Button("移除",role:.destructive){
                    monitor.perform("remove",["id":form.id]){form.load(fallback:choices.first?.text("routeId") ?? "")}
                }
            } message:{Text("选题池中已有的内容将保留。")}
    }
}

private final class MonitorTabs:ObservableObject {
    @Published var selection=0
    @Published var search=""
    @Published var onlyNew=true
    @Published var daily=""
    @Published var channel=""
    init(_ selection:Int){self.selection=selection}
}

private struct MonitorItems:View {
    @ObservedObject var monitor:MonitorModel
    @ObservedObject var page:MonitorTabs
    private var entries:[JSON] {
        monitor.items.filter {item in
            (!page.onlyNew || item["enqueued"] as? Bool != true) &&
            (page.search.clean.isEmpty || ["title","summary","author","platform"].contains{
                item.text($0).localizedCaseInsensitiveContains(page.search.clean)
            })
        }
    }
    private func row(_ item:JSON)->some View {
        let added=item["enqueued"] as? Bool==true
        let published=item.timestamp("publishedAt")
        let date=published>0 ? Date(timeIntervalSince1970:published).formatted(.dateTime.month().day().hour().minute()):""
        let meta=[item.text("platform"),item.text("author"),date,item.text("stats")].filter{!$0.isEmpty}
        return HStack(spacing:20){
            VStack(alignment:.leading,spacing:6){
                Text(item.text("title")).fontWeight(.semibold).lineLimit(2)
                Text(item.text("summary")).lineLimit(2).foregroundStyle(muted)
                Text(meta.joined(separator:"   ·   ")).font(.caption).foregroundStyle(accent).lineLimit(1)
            }.textSelection(.enabled)
            Spacer()
            Button(added ? "已入池":"加入选题池"){monitor.perform("enqueue",["id":item.text("id")])}
                .disabled(added)
        }.padding(14).background(fog,in:RoundedRectangle(cornerRadius:10))
    }
    var body:some View {
        let list=entries
        VStack(spacing:14){
            HStack {
                TextField("搜索标题、摘要、平台或作者",text:$page.search)
                Toggle("仅未入池",isOn:$page.onlyNew)
                Text("\(list.count) 题").foregroundStyle(muted)
            }
            if list.isEmpty{
                ContentUnavailableView("暂无匹配的候选题",systemImage:"tray",description:Text("巡检后可在这里挑选新题，或关闭「仅未入池」查看已添加内容。"))
            }else{
                ScrollView {
                    LazyVStack(spacing:10){ForEach(list.indices,id:\.self){i in row(list[i])}}
                }
            }
        }
    }
}

private struct MonitorBudget:View {
    @ObservedObject var monitor:MonitorModel
    @ObservedObject var page:MonitorTabs
    private func quota(_ name:String,_ used:Int,_ cap:Int,_ field:Binding<String>)->some View {
        VStack(alignment:.leading,spacing:10){
            HStack {Text(name).font(.headline);Spacer();Text("今日已用 \(used) / \(cap) 次").monospacedDigit()}
            ProgressView(value:Double(min(used,cap)),total:Double(max(cap,1))).tint(accent)
            HStack {
                Text("每日上限")
                TextField(String(cap),text:field).frame(width:90)
                Text("次").foregroundStyle(muted)
            }
        }.padding(18).background(fog,in:RoundedRectangle(cornerRadius:12))
    }
    private func save(){
        guard let daily=Int(page.daily.isEmpty ? String(monitor.dailyCap):page.daily.clean),
              let channel=Int(page.channel.isEmpty ? String(monitor.channelCap):page.channel.clean),
              (0...100000).contains(daily),(0...100000).contains(channel) else{
            monitor.note="请求上限需为 0 至 100000 的整数。";return
        }
        monitor.perform("caps",["dailyCap":daily,"channelCap":channel])
    }
    var body:some View {
        VStack(alignment:.leading,spacing:18){
            Text("TikHub 请求预算").font(.title3.bold())
            HStack(spacing:15) {
                quota("所有频道",monitor.dailyUsed,monitor.dailyCap,$page.daily)
                quota("当前频道",monitor.channelUsed,monitor.channelCap,$page.channel)
            }
            HStack{
                Text("任一上限用完后，暂停当日 TikHub 请求。设为 0 可关闭对应额度。").foregroundStyle(muted)
                Spacer()
                Button("保存请求上限"){save()}.buttonStyle(.borderedProminent)
            }
            Divider()
            Label("TikHub 授权",systemImage:"key").font(.headline)
            MediaSecret(title:"TikHub API Key",endpoint:Direct.tikhubService,changed:{})
            Text("密钥仅存入本机钥匙串。付费接口固定使用 "+Direct.tikhubService+"。免费订阅和同步公开目录无需密钥。")
                .font(.caption).foregroundStyle(muted)
            Spacer()
        }.padding(16).controlSize(.large)
    }
}

private struct RouteFields {
    var id="",platform="",name="",label="",path="",method="GET",mode="search"
    var query="",placeholder="",extra="",mapping="",regex=""
    init(_ r:JSON=[:]) {
        id=r.text("routeId");platform=r.text("platform");name=r.text("platformLabel")
        label=r.text("modeLabel");path=r.text("path")
        if !r.text("method").isEmpty {method=r.text("method")}
        if !r.text("mode").isEmpty {mode=r.text("mode")}
        query=r.text("queryParam");placeholder=r.text("placeholder")
        extra=r.jsonText("extra");mapping=r.jsonText("mapping")
        regex=r.text("urlExtractRegex")
    }
    func data()throws->JSON {
        guard path.clean.range(of:"^/api/v1/[A-Za-z0-9_/-]{2,160}\\z",options:.regularExpression) != nil,
              !path.clean.contains("//") else{throw Direct.Failure(info:"请填写 /api/v1/ 开头的接口路径，不含域名、参数或链接。")}
        let rid=id.clean.isEmpty ? "custom_"+UUID().uuidString:id.clean
        return ["routeId":rid,"platform":platform.clean,"platformLabel":name.clean,"mode":mode,
                "modeLabel":label.clean,"method":method,"path":path.clean,"queryParam":query.clean,
                "placeholder":placeholder.clean,"urlExtractRegex":regex.clean,
                "extra":try monitorObject(extra,"默认参数"),"mapping":try monitorObject(mapping,"字段映射")]
    }
}

private final class RouteDraft:ObservableObject {
    @Published var fields=RouteFields()
    @Published var filter=""
}

private struct MonitorRoutes:View {
    @ObservedObject var monitor:MonitorModel
    @ObservedObject var draft:RouteDraft
    let registered:(JSON)->Void
    private func candidates(_ rows:[JSON])->[JSON] {
        guard !draft.filter.clean.isEmpty else{return rows}
        return rows.filter{r in ["platformLabel","modeLabel","path","routeId"].contains{r.text($0).localizedCaseInsensitiveContains(draft.filter.clean)}}
    }
    private func group(_ title:String,_ rows:[JSON])->some View {
        VStack(alignment:.leading,spacing:8){
            Text(title+"  ·  \(rows.count)").fontWeight(.semibold)
            LazyVStack(alignment:.leading,spacing:7){
                ForEach(rows.indices,id:\.self){i in
                    let r=rows[i]
                    Button {draft.fields=RouteFields(r)} label:{
                        VStack(alignment:.leading,spacing:3){
                            Text(r.text("platformLabel")+"  ·  "+r.text("modeLabel")).lineLimit(1)
                            Text(r.text("method")+"  "+r.text("path")).lineLimit(2).font(.caption).foregroundStyle(muted)
                        }.frame(maxWidth:.infinity,alignment:.leading).padding(9)
                            .background(.white,in:RoundedRectangle(cornerRadius:7))
                    }.buttonStyle(.plain)
                }
            }
        }
    }
    private func sync(_ cache:Bool){
        monitor.perform("sync",["query":draft.filter.clean,"cached":cache])
    }
    private var directory:some View {
        VStack(alignment:.leading,spacing:12){
            Text("接口目录").font(.headline)
            TextField("按路径、平台、接口名筛选",text:$draft.filter)
            HStack{
                Button("读取本机缓存"){sync(true)}
                Button("同步 OpenAPI"){sync(false)}
            }
            Text("仅下载公开目录。选中后请核对参数，再注册为自定义接口。").font(.caption).foregroundStyle(muted)
            ScrollView {
                VStack(alignment:.leading,spacing:14){
                    group("已注册",candidates(monitor.routes.filter{$0.text("group")=="自定义"}))
                    group("公开目录候选",candidates(monitor.synced))
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }.padding(15).frame(width:310).background(fog,in:RoundedRectangle(cornerRadius:12))
    }
    private var identity:some View {
        Grid(alignment:.leading,horizontalSpacing:15,verticalSpacing:11){
            GridRow {Text("平台");HStack{TextField("平台标识",text:$draft.fields.platform);TextField("平台显示名",text:$draft.fields.name)}}
            GridRow {Text("路由编号");TextField("留空自动生成",text:$draft.fields.id)}
            GridRow {
                Text("类型")
                HStack{
                    Picker("类型",selection:$draft.fields.mode){
                        Text("账号 / 频道").tag("account");Text("搜索").tag("search")
                        Text("榜单").tag("trend");Text("详情 · 仅统计").tag("detail")
                    }.labelsHidden().frame(width:155)
                    TextField("方式显示名",text:$draft.fields.label)
                }
            }
            GridRow {
                Text("请求")
                HStack{
                    Picker("方法",selection:$draft.fields.method){Text("GET").tag("GET");Text("POST").tag("POST")}
                        .labelsHidden().frame(width:88)
                    TextField("/api/v1/platform/endpoint",text:$draft.fields.path)
                }
            }
            GridRow {Text("主查询参数");TextField("例如 keyword，留空表示无需输入",text:$draft.fields.query)}
            GridRow {Text("输入提示");TextField("可选，提示需要输入的账号或关键词",text:$draft.fields.placeholder)}
            GridRow {Text("默认参数");TextField("可选，JSON 对象",text:$draft.fields.extra,axis:.vertical).lineLimit(1...4)}
            GridRow {Text("字段映射");TextField("可选，如 {\"titleKeys\":[\"title\"]}",text:$draft.fields.mapping,axis:.vertical).lineLimit(1...5)}
            GridRow {Text("主页 ID");TextField("可选，如 example.com/user/([a-zA-Z0-9_-]+)",text:$draft.fields.regex)}
        }
    }
    private func save(){
        do{
            let row=try draft.fields.data()
            monitor.perform("route",["route":row]) {
                guard let saved=monitor.routes.first(where:{$0.text("routeId")==row.text("routeId")}) else{return}
                draft.fields=RouteFields(saved)
                if saved.text("mode") != "detail" {registered(saved)}
            }
        }catch{monitor.note=error.localizedDescription}
    }
    var body:some View{
        HStack(alignment:.top,spacing:24){
            directory
            VStack(alignment:.leading,spacing:13){
                HStack{
                    Text("自定义 TikHub 接口").font(.headline)
                    Spacer()
                    Button("新建接口"){draft.fields=RouteFields()}
                }
                ScrollView {identity.padding(3).frame(maxWidth:.infinity,alignment:.leading)}
                HStack{
                    Text("仅限 api.tikhub.io 的只读查询，参数中请勿填写密钥。")
                        .font(.caption).foregroundStyle(muted)
                    Spacer()
                    Button("注册接口"){save()}.buttonStyle(.borderedProminent).controlSize(.large)
                        .disabled(draft.fields.path.clean.isEmpty)
                }
            }.padding(.vertical,8)
        }
    }
}

struct MonitorPane:View {
    @ObservedObject private var m:ChannelModel
    @ObservedObject private var monitor:MonitorModel
    @StateObject private var page:MonitorTabs
    @StateObject private var source=Subscription()
    @StateObject private var route=RouteDraft()
    @Environment(\.dismiss) private var dismiss
    init(m:ChannelModel,tab:Int=0) {
        self.m=m;self.monitor=m.monitor
        _page=StateObject(wrappedValue:MonitorTabs(tab))
    }
    private var header:some View {
        HStack(spacing:14){
            Image(systemName:"antenna.radiowaves.left.and.right").font(.title).foregroundStyle(accent)
            VStack(alignment:.leading,spacing:4){
                Text("监控订阅").font(.title2.bold())
                Text(m.recipes.channel+"   ·   "+monitor.summary).foregroundStyle(muted).lineLimit(1)
            }
            Spacer()
            Button {monitor.poll(force:true)} label:{Label("立即巡检",systemImage:"arrow.clockwise")}
                .controlSize(.large).disabled(monitor.working || monitor.enabled.isEmpty || m.busy)
            Button("完成"){dismiss()}.controlSize(.large).keyboardShortcut(.cancelAction)
        }
    }
    @ViewBuilder private var panel:some View {
        switch page.selection {
        case 1:MonitorItems(monitor:monitor,page:page)
        case 2:MonitorBudget(monitor:monitor,page:page)
        case 3:MonitorRoutes(monitor:monitor,draft:route){r in
            source.load(fallback:r.text("routeId"));page.selection=0
        }
        default:SourceEditor(monitor:monitor,form:source){page.selection=3}
        }
    }
    var body:some View{
        VStack(spacing:15){
            header
            Picker("管理监控源",selection:$page.selection){
                Text("监控源").tag(0)
                Text("候选题 · \(monitor.items.count)").tag(1)
                Text("用量与密钥").tag(2)
                Text("＋ 自定义 TikHub 接口").tag(3)
            }.labelsHidden().pickerStyle(.segmented).controlSize(.large)
            panel.frame(maxWidth:.infinity,maxHeight:.infinity).disabled(monitor.working || m.busy)
            Divider()
            HStack(spacing:8){
                if monitor.working {ProgressView().controlSize(.small)}
                Text(monitor.note.isEmpty ? "每分钟检查到期的订阅，连续 3 次临时失败会暂停该源。":monitor.note)
                    .lineLimit(2).help(monitor.note)
                Spacer()
                Text("TikHub  ·  全部 \(monitor.dailyUsed)/\(monitor.dailyCap)  ·  本频道 \(monitor.channelUsed)/\(monitor.channelCap)")
                    .monospacedDigit()
            }.font(.caption).foregroundStyle(muted)
        }.padding(22).frame(width:990,height:680)
            .font(.system(size:13)).foregroundStyle(ink).background(Color.white)
            .environment(\.colorScheme,.light).tint(accent)
            .onAppear{
                if let first=monitor.sources.first {source.load(first)}
            }
    }
}
