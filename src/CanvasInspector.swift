import SwiftUI

struct CanvasInspector:View {
    @ObservedObject var model:CanvasModel
    @ObservedObject var store:RecipeStore
    let row:CanvasNode
    private func string(_ key:String,_ fallback:String="")->Binding<String>{
        Binding(get:{
            guard let now=model.nodes.first(where:{$0.id==row.id}) else{return fallback}
            return now.data[key] as? String ?? fallback
        },set:{model.set(key,$0,id:row.id)})
    }
    private func integer(_ key:String,_ fallback:Int)->Binding<Int>{
        Binding(get:{Int(model.nodes.first{$0.id==row.id}?.number(key,Double(fallback)) ?? Double(fallback))},
                set:{model.set(key,$0,id:row.id)})
    }
    private func area(_ title:String,_ key:String,_ placeholder:String,_ lines:Int=2)->some View {
        VStack(alignment:.leading,spacing:5){
            Text(title).font(.caption.weight(.medium)).foregroundStyle(muted)
            TextField(placeholder,text:string(key),axis:.vertical).lineLimit(lines...max(lines,5))
        }
    }
    private var aspect:some View {
        Picker("画幅",selection:string("aspect","16:9")){
            Text("横屏 16:9").tag("16:9")
            Text("竖屏 9:16").tag("9:16")
        }.pickerStyle(.segmented)
    }
    private var duration:some View {
        Stepper(value:integer("duration",5),in:1...120) {
            Text("时长   \(Int(row.number("duration",5))) 秒")
        }
    }
    private var video:some View {
        VStack(alignment:.leading,spacing:10){
            Picker("方式",selection:string("mode","text_to_video")){
                Text("文生视频").tag("text_to_video")
                Text("首帧生视频").tag("image_to_video")
                Text("首尾帧过渡").tag("first_last_frame")
                Text("多角色参考").tag("reference_to_video")
            }
            if row.text("mode")=="reference_to_video"{
                Picker("参考",selection:string("referenceFormat","image_urls")){
                    Text("图片数组 · image_urls").tag("image_urls")
                    Text("角色元素 · elements").tag("elements")
                    Text("自动").tag("auto")
                }
            }
            if model.incoming(row.id,.script).isEmpty {duration}
            else {Text("时长随上游分镜脚本。").font(.caption).foregroundStyle(muted)}
        }
    }
    private var cloud:some View {
        VStack(alignment:.leading,spacing:9){
            if row.kind == .video {video}
            aspect
            area("画面提示词","prompt","镜头运动、主体与场景",3)
            VidMuseSelection(model:string("model"),video:row.kind == .video,canvas:true)
            HStack{
                Text("分辨率")
                TextField("分辨率",text:string("resolution",row.kind == .video ? "720p":"default"))
            }
            Text("运行时向 VidMuse 发送提示词和相连的参考素材，可能消耗额度。").font(.caption).foregroundStyle(muted)
        }
    }
    private var priorVoice:Bool {row.text("tts")=="eleven" || row.text("tts")=="elevenlabs"}
    private var speech:some View {
        VStack(alignment:.leading,spacing:9){
            if row.kind == .stage || model.incoming(row.id,.script).isEmpty {
                area("配音台词","line","填写口播台词或连接分镜脚本")
            }else{Text("台词随上游分镜脚本。").font(.caption).foregroundStyle(muted)}
            let chosen=Binding<String>(get:{priorVoice ? "eleven":"local"},set:{choice in
                model.set("tts",choice,id:row.id)
                let defaults=model.channel?.recipes.draft
                let voice=choice=="eleven" ? defaults?.elevenVoice:defaults?.voice
                model.set("voice",voice ?? "",id:row.id)
            })
            Picker("配音",selection:chosen){Text("系统音色").tag("local");Text("ElevenLabs").tag("eleven")}
                .pickerStyle(.segmented)
            if priorVoice {
                ElevenSelection(voice:string("voice"),model:string("voiceModel"),inherited:model.channel?.recipes.draft.elevenModel ?? Direct.defaultElevenModel)
                Text("云端配音可能计费。").font(.caption).foregroundStyle(muted)
            } else {
                TextField("系统音色名",text:string("voice"))
                Stepper("语速   \(Int(row.number("rate",210)))",value:integer("rate",210),in:80...360)
            }
        }
    }
    private var avatar:some View {
        VStack(alignment:.leading,spacing:9){
            aspect
            let linked = !model.incoming(row.id,.image).isEmpty
            let fallback=model.channel?.recipes.draft.presenter ?? ""
            Label(linked ? "使用上游参考图":fallback.isEmpty ? "请连接参考图或选择频道主持人":"使用频道主持人",
                  systemImage:"person.crop.square").font(.caption).foregroundStyle(muted)
            AvatarSelection(model:string("avatarModel"),inherited:model.channel?.recipes.draft.avatarModel ?? Presenter.defaultModel)
            area("表演与机位","prompt","默认正面自然口播，可补充动作")
            if model.incoming(row.id,.audio).isEmpty {
                speech
            }else{
                Label("复用上游配音，无需再次合成。",systemImage:"waveform").font(.caption).foregroundStyle(muted)
            }
            Text("运行时将形象、语音和表演提示发送至 ElevenLabs，可能计费。").font(.caption).foregroundStyle(muted)
        }
    }
    private func choice(_ label:String,_ key:String,_ keys:[String],_ names:[String:String])->some View {
        let selected=string(key)
        let valid=Binding<String>(get:{keys.contains(selected.wrappedValue) ? selected.wrappedValue:""},
                                  set:{selected.wrappedValue=$0})
        return Picker(label,selection:valid){
            Text("自动").tag("")
            ForEach(keys,id:\.self){key in Text(names[key] ?? key).tag(key)}
        }
    }
    @ViewBuilder private var stageDesign:some View {
        if let layouts=model.stageLayouts(row,store:store) {
            if layouts.count>1 {
                choice("版式","layoutMode",layouts,ChannelModel.layoutNames)
            } else if let key=layouts.first {
                LabeledContent("版式",value:ChannelModel.layoutNames[key] ?? key)
            }
            let keys=model.stageComponents(row)
            if !keys.isEmpty {
                choice("图解","component",keys,["concept_focus":"主体聚焦","layered_cutaway":"分层剖面",
                                            "flow_journey":"流向路径","timeline_steps":"步骤时间轴","dual_compare":"双项对照"])
                if keys.count==2 {
                    Text("台词用中文逗号分出两个短句，可选流程、步骤与对照。").font(.caption).foregroundStyle(muted)
                }
            }
        } else if row.text("code").isEmpty {
            Picker("信息板",selection:integer("board",0)){
                Text("01").tag(0);Text("02").tag(1);Text("03").tag(2)
            }.pickerStyle(.segmented)
        }
    }
    private var stage:some View {
        VStack(alignment:.leading,spacing:9){
            aspect
            speech
            stageDesign
            area("StageKit 3.0 · 可选","code","留空使用本机图解",3)
        }
    }
    private var sequence:some View {
        VStack(alignment:.leading,spacing:9){
            aspect
            Picker("音轨",selection:string("mode","auto")){
                Text("接入配音或沿用原声").tag("auto")
                Text("按分镜台词逐镜配音").tag("voice")
            }
            if row.text("mode")=="voice"{
                let paid=model.channel?.recipes.draft.tts=="eleven"
                Text(paid ? "沿用频道 ElevenLabs 配音，可能计费。":"使用当前频道的本机音色。")
                    .font(.caption).foregroundStyle(muted)
            }
            Text("按下方视频顺序合片，成片归入当前频道待审库。").font(.caption).foregroundStyle(muted)
        }
    }
    @ViewBuilder private var details:some View {
        switch row.kind {
        case .character:
            Button {model.importAsset()} label:{Label("导入本机参考图",systemImage:"photo.on.rectangle")}
                .disabled(!model.incoming(row.id,.image).isEmpty)
            area("固定外观锚点词","anchor","角色特征、发型、服装与配色",4)
        case .script:
            Button{model.importAsset()} label:{Label("导入脚本",systemImage:"doc.text")}
            TextField("场次镜号",text:string("shot"))
            duration
            area("动作与画面","prompt","角色走位、场景变化",3)
            area("对白 / 旁白","line","台词沿连线传入下游",3)
        case .video,.image:cloud
        case .stage:stage
        case .avatar:avatar
        case .sequence:sequence
        }
    }
    private func input(_ edge:CanvasEdge,_ index:Int,_ count:Int)->some View {
        let src=model.nodes.first{$0.id==edge.from}
        return HStack(spacing:7){
            Circle().fill(edge.port.tint).frame(width:7,height:7)
            Text("\(index+1)").monospacedDigit().foregroundStyle(muted)
            Button(src?.name ?? "未知输入"){model.pick(edge.from)}.lineLimit(1)
            Spacer()
            if count>1{
                Button{model.reorder(edge,-1)}label:{Image(systemName:"chevron.up")}.disabled(index==0).help("提前")
                Button{model.reorder(edge,1)}label:{Image(systemName:"chevron.down")}.disabled(index+1==count).help("移后")
            }
            Button{model.disconnect(edge)}label:{Image(systemName:"xmark.circle")}.help("撤销连线")
        }.buttonStyle(.plain).font(.system(size:12)).padding(8).background(fog,in:RoundedRectangle(cornerRadius:7))
    }
    private func choices(_ port:CanvasPort)->some View {
        let edges=model.incoming(row.id,port)
        let sources=model.nodes.filter{n in
            n.id != row.id && row.kind.accepts(n.kind,port) && !edges.contains(where:{$0.from==n.id})
        }
        let title=port == .image && row.text("mode")=="first_last_frame" ? "图像 · 先首帧后尾帧":port.label+"输入"
        return VStack(alignment:.leading,spacing:5){
            HStack{
                Text(title).font(.caption.weight(.semibold)).foregroundStyle(port.tint)
                Spacer()
                Menu{
                    ForEach(sources){source in
                        Button(source.name){model.connect(source.id,row.id,port)}
                    }
                }label:{Label("连入",systemImage:"plus")}.fixedSize().controlSize(.small).disabled(sources.isEmpty || edges.count>=row.kind.capacity(port))
            }
            ForEach(edges.indices,id:\.self){i in input(edges[i],i,edges.count)}
        }
    }
    private var runName:String {
        if row.kind == .sequence{return row.state=="ready" ? "重新合成为待审成片":"合成为待审成片"}
        if row.state=="failed"{return "重试此节点"}
        if row.state=="ready"{return "重新生成"}
        return "运行此节点"
    }
    private var actions:some View {
        VStack(spacing:8){
            if row.state=="ready" && row.kind != .script {
                HStack{
                    Button {model.preview(row)} label:{Label("预览",systemImage:"play.fill")}
                    if row.kind.outputs.contains(.audio) {Button("试听"){model.preview(row,audio:true)}}
                    if row.kind == .sequence {Button("去审片"){model.review()}}
                }
            }
            if row.kind == .stage && row.state=="ready",let channel=model.channel {
                let style=(row.data["renderedLook"] as? JSON)?["styleId"] as? String
                let source:JSON=["boardId":model.boardId,"nodeId":row.id,"channelId":channel.recipes.channelId]
                ExemplarButton(fields:source,preferred:style ?? model.overridePack)
                    .disabled(model.busy || model.dirty || model.saving || row.data["substituted"] as? Bool==true)
            }
            if ![.character,.script].contains(row.kind) {
                Button {model.run(row.id)} label:{Text(runName).frame(maxWidth:.infinity)}
                    .buttonStyle(.borderedProminent).controlSize(.large)
            }
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:12){
            HStack {
                Label(row.kind.name,systemImage:row.kind.icon).font(.headline).foregroundStyle(row.kind.tint)
                Spacer()
                Button{model.confirmRemoval=true}label:{Image(systemName:"trash")}.buttonStyle(.plain).help("移除节点")
            }
            ScrollView {
                VStack(alignment:.leading,spacing:11){
                    TextField(row.kind == .sequence ? "成片标题":"节点名称",text:string("name")).fontWeight(.medium)
                    if row.state=="failed"{Text(row.text("error")).font(.caption).foregroundStyle(.red)}
                    details
                    if !row.kind.inputs.isEmpty {Divider()}
                    ForEach(row.kind.inputs,id:\.self){port in choices(port)}
                }.padding(.trailing,4).padding(.vertical,3)
            }
            actions
        }.id(row.id).textFieldStyle(.roundedBorder).disabled(model.busy)
    }
}
