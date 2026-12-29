import SwiftUI
import AVKit
struct ActionStyle:ButtonStyle {
    var primary=false
    @Environment(\.isEnabled) var enabled
    func makeBody(configuration:Configuration)->some View{
        configuration.label.font(.system(size:14,weight:.semibold)).lineLimit(1)
            .foregroundStyle(primary ? Color.white:ink)
            .padding(.horizontal,17).frame(height:40)
            .background(primary ? accent:Color.white,in:RoundedRectangle(cornerRadius:10))
            .overlay(RoundedRectangle(cornerRadius:10).stroke(primary ? accent:rule))
            .opacity(enabled ? (configuration.isPressed ? 0.67:1):0.45)
    }
}
extension View {
    func panel()->some View{
        self.background(Color.white,in:RoundedRectangle(cornerRadius:17))
            .overlay(RoundedRectangle(cornerRadius:17).stroke(rule,lineWidth:1))
    }
}
struct Studio:View {
    @ObservedObject var m:ChannelModel
    let tabs=["频道与选题","分镜轨道","审片与交付","真画布"]
    var body:some View{
        VStack(spacing:0){
            HStack(spacing:12) {
                Image(systemName:"play.square.stack.fill").font(.system(size:24,weight:.semibold)).foregroundStyle(accent)
                Text("Oryn").font(.system(size:24,weight:.bold,design:.rounded))
                Spacer()
                ForEach(tabs.indices,id:\.self){i in
                    Button{m.navigate(i)}label:{
                        HStack(spacing:9){
                            Text(String(i+1)).font(.system(size:12,weight:.bold,design:.rounded)).frame(width:22,height:22)
                                .background(m.tab==i ? accent:rule,in:Circle()).foregroundStyle(m.tab==i ? .white:muted)
                            Text(tabs[i]).font(.system(size:14,weight:.semibold)).foregroundStyle(m.tab==i ? accent:muted)
                        }.padding(.horizontal,14).padding(.vertical,9).background(m.tab==i ? accent.opacity(0.08):Color.clear,in:RoundedRectangle(cornerRadius:11))
                    }.buttonStyle(.plain)
                }
                Spacer()
                Circle().fill(m.busy ? .orange:Color(red:0.05,green:0.62,blue:0.4)).frame(width:8,height:8)
                Text(m.automationPhase=="waiting" ? "自动化待命":m.busy ? "制作中":"本机工作区").font(.system(size:13,weight:.medium)).foregroundStyle(muted)
                Button{m.recipes.settingsFocus="direct";m.diagnostic.toggle()}label:{
                    Label("模型与密钥设置",systemImage:"gearshape").font(.system(size:13,weight:.medium)).fixedSize()
                }.buttonStyle(.bordered).popover(isPresented:$m.diagnostic){SettingsPane(m:m,focus:m.recipes.settingsFocus)}
            }.padding(.leading,92).padding(.trailing,26).frame(height:72).background(.white)
            Divider()
            Group{
                if m.tab==0 {TopicsPane(m:m)}
                else if m.tab==1 {EditPane(m:m)}
                else if m.tab==3 {TrueCanvas(m:m)}
                else {ReviewPane(m:m)}
            }.padding(.horizontal,26).padding(.vertical,19).frame(maxWidth:.infinity,maxHeight:.infinity)
            HStack(spacing:9){
                if m.busy{ProgressView().controlSize(.small)}
                else{Image(systemName:"tray.full")}
                Text(m.busy ? m.runningTitle : (m.status.isEmpty ? "本地保存   ·   制作完成后由你确认":m.status)).lineLimit(1).help(m.busy ? m.runningTitle:m.status)
                Spacer()
                if m.busy{Button(m.automating ? "停止自动化":"停止制作"){m.stopProduction()}.buttonStyle(.bordered).disabled(m.stopping)}
                Text("待审 \(m.pending.count)    ·    全部 \(m.files.count)").monospacedDigit()
            }.font(.system(size:13)).foregroundStyle(muted).padding(.horizontal,30).frame(height:40).background(.white)
        }
        .foregroundStyle(ink).tint(accent).background(fog).environment(\.colorScheme,.light).preferredColorScheme(.light).ignoresSafeArea()
        .onReceive(NotificationCenter.default.publisher(for:NSNotification.Name("ReloadShelf"))){_ in m.refresh()}
        .alert("Oryn",isPresented:Binding(get:{!m.message.isEmpty},set:{if !$0{m.message=""}})){
            Button("好"){m.message=""}
        }message:{Text(m.message)}
    }
}
struct SettingsPane:View{
    @ObservedObject var m:ChannelModel
    var focus="direct"
    private let sections=[("direct","写稿与动效"),("eleven","ElevenLabs"),("vidmuse","VidMuse"),("tikhub","TikHub")]
    private func card<Body:View>(_ id:String,@ViewBuilder _ content:()->Body)->some View{
        content().frame(maxWidth:.infinity,alignment:.leading).padding(16).panel().id(id)
    }
    var body:some View {
        ScrollViewReader{scroll in
            VStack(alignment:.leading,spacing:12){
                HStack {
                    Text("模型与密钥设置").font(.title2.bold())
                    Spacer()
                    ForEach(sections,id:\.0){entry in
                        Button(entry.1){withAnimation{scroll.scrollTo(entry.0,anchor:.top)}}.controlSize(.small)
                    }
                }.padding(.horizontal,18).padding(.top,16)
                ScrollView{
                    VStack(alignment:.leading,spacing:14){
                        card("direct"){DirectPane(store:m.recipes).disabled(m.busy)}
                        card("eleven"){ElevenPanel(changed:m.checkReady,disabled:m.busy || m.canvas.isRunning)}
                        card("vidmuse"){VidMusePanel(disabled:m.busy || m.canvas.isRunning)}
                        card("tikhub"){TikHubPanel().disabled(m.busy)}
                        workspace.padding(.horizontal,8)
                    }.padding(.horizontal,16).padding(.vertical,3).padding(.bottom,16)
                }.onAppear{if focus != "direct"{DispatchQueue.main.async{scroll.scrollTo(focus,anchor:.top)}}}
            }.background(fog)
        }.frame(width:572,height:640)
    }
    private var workspace:some View{
        VStack(alignment:.leading,spacing:12){
            Text("当前工作区").font(.headline)
            Text(Package.home.path).font(.caption).textSelection(.enabled)
            if Package.env["ORYN_WORKSPACE"]==nil{
                HStack{
                    Button("切换到已迁移副本"){m.workspaceSelection(false)}
                    Button("恢复预览工作区"){m.workspaceSelection(true)}
                }.disabled(m.busy)
                Text(m.nextWorkspace).font(.caption).foregroundStyle(muted)
            }
            Divider()
            Text(m.readiness).foregroundStyle(muted)
            Button("打开成片目录"){
                let u=Package.home.appendingPathComponent("Films")
                if FileManager.default.fileExists(atPath:u.path){NSWorkspace.shared.open(u)}
            }
            Divider()
            Button("重新关联已移动的剪映草稿"){m.relinkDraft()}.disabled(m.busy)
            DisclosureGroup("开发者诊断") {
                VStack(alignment:.leading,spacing:8){
                    Text("构建版本 "+(Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""))
                    Text(Package.home.path).textSelection(.enabled)
                    Text("本机渲染   ·   1080p / 60 fps")
                    Button("重新读取工单"){m.refresh()}
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.top,8)
            }
        }
    }
}
struct Heading:View {
    let icon:String,name:String,desc:String
    var body:some View {
        HStack(spacing:12){
            Image(systemName:icon).foregroundStyle(accent).font(.system(size:19,weight:.medium)).frame(width:40,height:40).background(accent.opacity(0.09),in:RoundedRectangle(cornerRadius:10))
            VStack(alignment:.leading,spacing:4){
                Text(name).font(.system(size:20,weight:.bold))
                Text(desc).font(.system(size:12)).foregroundStyle(muted).lineLimit(1)
            }
        }
    }
}
struct TopicsPane:View{
    @ObservedObject var m:ChannelModel
    var body:some View{
        HStack(spacing:20){
            VStack(alignment:.leading,spacing:12){
                Heading(icon:"slider.horizontal.3",name:"频道配方",desc:"锁定声音、文案和视觉空间")
                Divider()
                RecipePanel(store:m.recipes,onVoiceChange:m.checkReady,configure:{target in
                    m.recipes.settingsFocus=target;m.diagnostic=true
                },localReady:!m.sampleVoice.isEmpty).disabled(m.busy).frame(maxWidth:.infinity,maxHeight:.infinity)
            }.padding(20).frame(width:455).panel()
            VStack(alignment:.leading,spacing:16){
                HStack {
                    Heading(icon:"text.alignleft",name:"选题池",desc:"按行制作，空白和重复选题自动跳过")
                    Spacer()
                    Button{m.addSource()}label:{Label("导入选题",systemImage:"square.and.arrow.down")}.buttonStyle(.bordered).disabled(m.busy)
                }
                Divider()
                MonitorSummary(m:m)
                HStack{
                    Text("每行一题，标题与简介之间用 | 分隔").font(.system(size:13)).foregroundStyle(muted)
                    Spacer()
                    Text("\(m.pool.count) 题").font(.system(size:12,weight:.semibold)).foregroundStyle(accent).monospacedDigit()
                }
                if m.files.isEmpty{
                    HStack(spacing:10){
                        Image(systemName:m.ready ? "checkmark.circle.fill":"info.circle").foregroundStyle(m.ready ? Color.green:muted)
                        VStack(alignment:.leading,spacing:3){
                            Text(m.readiness).font(.system(size:13,weight:.semibold))
                            Text("离线免费体验 · 无需账号").font(.caption).foregroundStyle(muted)
                        }
                        Spacer()
                        Button(!m.sampleVoice.isEmpty ? "制作免费样片":"重新检查"){if !m.sampleVoice.isEmpty{m.sample()}else{m.checkReady()}}.buttonStyle(.bordered).disabled(m.busy)
                    }.padding(11).background(accent.opacity(0.06),in:RoundedRectangle(cornerRadius:10))
                }
                TextEditor(text:$m.topics)
                    .font(.system(size:16)).foregroundStyle(ink).lineSpacing(7).scrollContentBackground(.hidden)
                    .padding(13).background(fog.opacity(0.7),in:RoundedRectangle(cornerRadius:12))
                    .overlay(RoundedRectangle(cornerRadius:12).stroke(rule))
                    .disabled(m.busy).onChange(of:m.topics){ m.storeTopics() }
                HStack{
                    Toggle("仅本次允许重做已完成选题",isOn:$m.allowRepeat).disabled(m.busy)
                    Spacer()
                    Text("1080p  ·  60 fps").monospacedDigit().foregroundStyle(muted)
                }.font(.callout)
                AutomationBar(m:m)
            }.padding(22).frame(maxWidth:.infinity,maxHeight:.infinity).panel()
        }
    }
}
struct FilmList:View{
    @ObservedObject var m:ChannelModel
    var body:some View{
        VStack(alignment:.leading,spacing:14){
            HStack{
                Text("成片库").font(.system(size:19,weight:.bold))
                Spacer()
                Text("\(m.pending.count) 待审").foregroundStyle(accent).fontWeight(.semibold)
                Button{m.refresh()}label:{Image(systemName:"arrow.clockwise")}.buttonStyle(.plain).help("刷新")
            }.padding(.horizontal,6)
            ScrollView{
                LazyVStack(spacing:8){
                    ForEach(m.files){f in
                        let on=m.film?.id==f.id && !m.planning
                        Button{m.select(f)}label:{
                            VStack(alignment:.leading,spacing:9){
                                HStack{
                                    Text(f.label).foregroundStyle(f.editable ? accent:muted).fontWeight(.medium)
                                    Spacer()
                                    Text(f.durationText).foregroundStyle(muted).monospacedDigit()
                                }.font(.system(size:12))
                                Text(f.title).font(.system(size:15,weight:.semibold)).multilineTextAlignment(.leading).lineLimit(2)
                                Text(f.stats).font(.system(size:12)).foregroundStyle(muted)
                            }.padding(14).frame(maxWidth:.infinity,alignment:.leading)
                             .background(on ? accent.opacity(0.075):fog.opacity(0.66),in:RoundedRectangle(cornerRadius:12))
                             .overlay(RoundedRectangle(cornerRadius:12).stroke(on ? accent:Color.clear,lineWidth:1.4))
                        }.buttonStyle(.plain).disabled(m.busy)
                    }
                }.padding(2)
            }
            if m.files.isEmpty{Text("制作完成后，成片会出现在这里。").foregroundStyle(muted).padding(8)}
        }.padding(16).frame(width:264).panel()
    }
}
struct EditPane:View{
    @ObservedObject var m:ChannelModel
    var body:some View{
        HStack(spacing:18){
            FilmList(m:m)
            VStack(alignment:.leading,spacing:14){
                HStack{
                    Heading(icon:"square.grid.2x2",name:m.planning ? "本地排镜":m.film?.title ?? "分镜轨道",desc:m.planning ? "搭配轨道，拖动分镜调整顺序":"点选镜头查看台词，改轨仅重做这一镜")
                    Spacer()
                    if !m.planning{Button("新建分镜"){m.newPlan()}.buttonStyle(.bordered)}
                }
                Divider()
                if m.planning{DraftPane(m:m)}
                else if let f=m.film,!m.shots.isEmpty {
                    ShotRail(folder:f.folder,shots:m.shots,selected:m.index,select:{m.seek($0)},change:{m.redo($0,$1)})
                        .frame(maxWidth:.infinity,maxHeight:.infinity).disabled(m.busy || !f.editable)
                    HStack{
                        ShotTextEditor(m:m,editable:f.editable)
                        Button("预览成片"){m.navigate(2)}.buttonStyle(ActionStyle(primary:true))
                    }
                }else{
                    Spacer()
                    Text(m.film?.state=="history" ? "历史影片可在审片页回看，原始分镜已封存。":"请选择一条成片，或新建分镜。").foregroundStyle(muted)
                    Spacer()
                }
            }.padding(20).frame(maxWidth:.infinity,maxHeight:.infinity).panel()
        }
    }
}
struct DraftPane:View{
    @ObservedObject var m:ChannelModel
    var body:some View{
        HStack(spacing:10){
            Label("本次画风",systemImage:"swatchpalette").fontWeight(.medium)
            Picker("本次画风",selection:$m.manualPackId){
                Text("跟随频道").tag("")
                ForEach(m.manualPacks.indices,id:\.self){i in
                    let pack=m.manualPacks[i]
                    Text(StyleCloneModel.menuTitle(pack)).tag(pack["id"] as? String ?? "")
                }
                if !m.manualPackId.isEmpty && !m.manualPacks.contains(where:{$0["id"] as? String==m.manualPackId}){
                    Text("请选择有效创作包").tag(m.manualPackId)
                }
            }.labelsHidden().frame(maxWidth:270)
            Button{m.loadManualPacks()}label:{Image(systemName:"arrow.clockwise")}.help("刷新共享创作库")
            Spacer()
            Text("仅用于本条，离开后恢复频道画风。").font(.caption).foregroundStyle(muted)
        }.disabled(m.busy).onAppear{m.loadManualPacks()}.onDisappear{m.manualPackId=""}
        List{
            ForEach($m.draft){$s in
                HStack(spacing:12){
                    Image(systemName:"line.3.horizontal").foregroundStyle(muted)
                    VStack{
                        TextField("配音台词",text:$s.line).textFieldStyle(.roundedBorder)
                        TextField("画面描述",text:$s.visual).textFieldStyle(.roundedBorder)
                    }
                    Picker("",selection:$s.track){
                        Text("信息卡").tag("card")
                        Text("代码动画").tag("code")
                        Text("数字人").tag("avatar")
                        Text("AI 视频").tag("video")
                    }.labelsHidden().frame(width:110)
                    Button{m.draft.removeAll{$0.id==s.id}}label:{Image(systemName:"minus.circle")}.buttonStyle(.plain)
                }.padding(.vertical,6)
            }.onMove{m.draft.move(fromOffsets:$0,toOffset:$1)}
        }.listStyle(.plain)
        HStack{
            Button("添加分镜"){m.draft.append(DraftShot(line:""))}.buttonStyle(ActionStyle())
            Spacer()
            Text("\(m.draft.count) 镜").foregroundStyle(muted)
            Button("制作本条"){m.start(true)}.buttonStyle(ActionStyle(primary:true)).disabled(m.busy || m.draft.isEmpty)
        }
    }
}
struct ReviewPane:View {
    @ObservedObject var m:ChannelModel
    var body:some View{
        HStack(spacing:18){
            FilmList(m:m)
            VStack(alignment:.leading,spacing:14){
                if let f=m.film,let p=m.player {
                    HStack{
                        Text(f.title).font(.system(size:21,weight:.bold)).lineLimit(1)
                        Spacer()
                        FeedbackButton(m:m)
                        if f.editable{
                            Button(m.reviewing ? "暂停连播":"连播本批"){m.playBatch()}.buttonStyle(.bordered).disabled(m.busy)
                        }
                        Text(f.label+"    ·    "+f.stats).font(.system(size:13)).foregroundStyle(muted)
                    }
                    FilmPlayer(player:p).frame(maxWidth:.infinity,maxHeight:.infinity)
                        .background(ink).clipShape(RoundedRectangle(cornerRadius:13))
                    if !m.shots.isEmpty{
                        ScrollView(.horizontal,showsIndicators:false){
                            HStack(spacing:6){
                                ForEach(m.shots.indices,id:\.self){i in
                                    let repl=m.shots[i]["substituted"] as? Bool ?? false
                                    Button{m.seek(i)}label:{
                                        Text("镜 \(i+1)"+(repl ? " · 替":"")).font(.system(size:12,weight:.medium))
                                            .foregroundStyle(i==m.index ? Color.white:(repl ? Color.orange:muted))
                                            .padding(.horizontal,12).padding(.vertical,7)
                                            .background(i==m.index ? accent:fog,in:RoundedRectangle(cornerRadius:8))
                                    }.buttonStyle(.plain)
                                }
                            }
                        }
                        ShotTextEditor(m:m,editable:f.editable)
                    }
                    Divider()
                    HStack(spacing:10){
                        Button{m.approve(false)}label:{Label("确认可用",systemImage:"checkmark.circle")}.buttonStyle(ActionStyle(primary:true)).disabled(!f.editable)
                        if m.batchFilms.count>1 && f.editable{
                            Button("确认本批 \(m.batchFilms.count) 条"){m.approve(true)}.buttonStyle(ActionStyle())
                        }
                        Menu {
                            Button("信息卡"){m.redo(m.index,"card")}
                            Button("代码动画"){m.redo(m.index,"code")}
                            Button("数字人"){m.redo(m.index,"avatar")}
                            Button("AI 视频"){m.redo(m.index,"video")}
                        } label:{Text("第 \(m.index+1) 镜换轨重做")}.fixedSize().controlSize(.large)
                            .disabled(!f.editable || m.shots.isEmpty)
                        Spacer()
                        Menu{
                            Button("导出 MP4 成片"){m.exportMovie()}
                            Button("导出剪映草稿"){m.draftDirectory()}.disabled(f.state=="history" || m.shots.isEmpty)
                        }label:{Label("导出",systemImage:"square.and.arrow.up")}.fixedSize().controlSize(.large)
                    }.disabled(m.busy)
                } else{
                    Spacer()
                    VStack(spacing:17){
                        Image(systemName:"film.stack").font(.system(size:40)).foregroundStyle(accent)
                        Text("尚无成片").font(.title2.bold())
                        FeedbackButton(m:m)
                        Button("返回选题池"){m.navigate(0)}.buttonStyle(ActionStyle(primary:true))
                    }.frame(maxWidth:.infinity)
                    Spacer()
                }
            }.padding(21).frame(maxWidth:.infinity,maxHeight:.infinity).panel()
        }
    }
}
