import SwiftUI

struct AutomationBar:View {
    @ObservedObject var m:ChannelModel
    @ObservedObject private var monitor:MonitorModel
    @ObservedObject private var recipes:RecipeStore
    init(m:ChannelModel){self.m=m;monitor=m.monitor;recipes=m.recipes}
    private var strategy:some View{
        HStack(spacing:10){
            Picker("目标",selection:$m.autoTarget){
                Text("4 条").tag(4);Text("8 条").tag(8);Text("12 条").tag(12)
                Text("巡航 · 至多 20 条").tag(20)
                if ![4,8,12,20].contains(m.autoTarget){Text("\(m.autoTarget) 条").tag(m.autoTarget)}
            }.fixedSize()
            Spacer(minLength:0)
            Toggle("自动巡检监控源补题",isOn:$m.autoPullMonitor)
                .disabled(monitor.enabled.isEmpty)
                .help(monitor.enabled.isEmpty ? "请先启用至少一个监控源":"每轮开工前先抓取新题，按各来源的自动入池设置补题。")
            Spacer(minLength:0)
            Picker("巡航",selection:$m.cruiseMode){
                Text("定量跑完即停").tag(0)
                Text("每 30 分钟补产").tag(30)
                Text("每 60 分钟补产").tag(60)
            }.labelsHidden().fixedSize().disabled(monitor.enabled.isEmpty || !m.autoPullMonitor)
                .help("驻留模式在选题耗尽时等待新题，达到本轮总上限后自动停止。")
        }.font(.system(size:12)).controlSize(.regular)
            .disabled(m.busy || recipes.protectedFile)
    }
    private var stop:some View {
        Button {m.stopProduction()} label:{
            Label(m.stopping ? "正在停止…":"自动化生产中 · 停止",systemImage:"stop.fill")
                .font(.system(size:14,weight:.semibold)).foregroundStyle(.white)
                .padding(.horizontal,17).frame(height:40)
                .background(Color(red:0.81,green:0.22,blue:0.24),in:RoundedRectangle(cornerRadius:10))
        }.buttonStyle(.plain).disabled(m.stopping)
    }
    var body:some View{
        VStack(spacing:12) {
            strategy
            Divider()
            HStack(spacing:10){
                Button("排分镜"){m.newPlan()}.buttonStyle(ActionStyle()).disabled(m.busy || m.pool.isEmpty)
                Button("只做下一条"){m.start(false,one:true)}.buttonStyle(ActionStyle()).disabled(m.busy || m.pool.isEmpty)
                Spacer()
                if m.automating {stop}
                else {
                    Button{m.start()}label:{Label("开启自动化生产",systemImage:"play.fill")}
                        .buttonStyle(ActionStyle(primary:true))
                        .disabled(m.busy || (m.autoPullMonitor && monitor.working) ||
                                  (m.pool.isEmpty && (!m.autoPullMonitor || monitor.enabled.isEmpty)))
                        .help("达到目标或选题耗尽时自动停止。成片进入待审库。")
                }
            }
        }
    }
}

struct ShotTextEditor:View {
    @ObservedObject var m:ChannelModel
    let editable:Bool
    var body:some View {
        HStack(spacing:10) {
            VStack(alignment:.leading,spacing:3){
                Text("第 \(m.index+1) 镜").foregroundStyle(muted).font(.callout)
                if m.shots.indices.contains(m.index),let name=m.shots[m.index]["renderedStyleName"] as? String {
                    let revision=m.shots[m.index]["renderedRevision"] as? Int
                    Text(name+(revision.map{" · v"+String($0)} ?? "")).font(.caption).foregroundStyle(accent)
                        .lineLimit(1).frame(maxWidth:120,alignment:.leading).help("本镜原始画风 · "+name)
                }
            }
            if editable && m.canEditLine {
                TextField("本镜台词",text:$m.lineChange,axis:.vertical)
                    .lineLimit(1...3).textFieldStyle(.roundedBorder)
                    .id((m.film?.path ?? "")+"#\(m.index)")
                    .help("修改台词后点「重做此镜」，只重配当前镜头。")
            }else{
                Text(m.chapter).lineLimit(2).frame(maxWidth:.infinity,alignment:.leading)
                    .help(editable ? "旧片缺少配音参数，仅支持保留原声调整画面。":m.chapter)
            }
            if editable {
                TextField("画面调整说明 · 可选",text:$m.visualChange).frame(maxWidth:195)
                if !m.shotLayouts.isEmpty {
                    Picker("版式",selection:$m.layoutChange){
                        Text("沿用版式").tag("")
                        ForEach(m.shotLayouts,id:\.self){key in
                            Text(ChannelModel.layoutNames[key] ?? key).tag(key)
                        }
                    }.labelsHidden().frame(width:108).help("默认沿用原片版式。修改后点「重做此镜」生效。")
                }
                Button("重做此镜"){m.redo(m.index)}
            }else if let film=m.film,film.state=="approved",m.shots.indices.contains(m.index){
                let shot=m.shots[m.index]
                let source:JSON=["id":film.id,"index":m.index,"channelId":film.channelId]
                ExemplarButton(fields:source,preferred:shot["renderedStyleId"] as? String ?? film.styleId)
                    .disabled(shot["substituted"] as? Bool==true)
                    .help(shot["substituted"] as? Bool==true ? "替补镜不能设为标杆。":"在共享创作包的修订草案中收藏本镜。")
            }
        }.disabled(m.busy)
    }
}
