import SwiftUI
import AVKit

/// The worker issues a digest for exactly three pairs. Keep the paths local to the workspace.
struct PackTrial:Identifiable {
    let id=UUID()
    let styleId:String,digest:String
    struct Pair:Identifiable {
        let id=UUID()
        let title:String,current:URL,candidate:URL
    }
    let pairs:[Pair]
    init?(_ object:JSON,styleId:String){
        guard let digest=object["previewDigest"] as? String,!digest.isEmpty,
              let entries=object["pairs"] as? [JSON],entries.count==3 else{return nil}
        var pairs=[Pair]()
        let base=Package.home.appendingPathComponent("Styles/"+styleId).path+"/"
        func clip(_ key:String,_ item:JSON)->URL? {
            guard let url=LocalMedia.file(item[key] as? String ?? ""),url.path.hasPrefix(base),
                  url.pathExtension=="mp4" else{return nil}
            return url
        }
        for entry in entries {
            guard let title=entry["title"] as? String,let old=clip("current",entry),
                  let new=clip("candidate",entry),old != new else{return nil}
            pairs.append(Pair(title:title,current:old,candidate:new))
        }
        guard Set(pairs.flatMap{[$0.current,$0.candidate]}).count==6 else{return nil}
        self.styleId=styleId;self.digest=digest;self.pairs=pairs
    }
}

struct PackRollback:Identifiable {
    let id=UUID()
    let styleId:String,revision:Int
}

private final class TrialPlayback:ObservableObject {
    @Published var group=0
    @Published var old:AVPlayer?
    @Published var new:AVPlayer?
    @Published var approved=false
    @Published var posters=[URL:NSImage]()
    private var posterTicket=UUID()
    @Published var watched=Set<UUID>()
    func show(_ pair:PackTrial.Pair) {
        pause()
        old=AVPlayer(url:pair.current);new=AVPlayer(url:pair.candidate)
        old?.isMuted=true;new?.isMuted=true
        posters=[:]
        let ticket=UUID()
        posterTicket=ticket
        for url in [pair.current,pair.candidate] {
            let generator=AVAssetImageGenerator(asset:AVURLAsset(url:url))
            generator.appliesPreferredTrackTransform=true
            generator.maximumSize=NSSize(width:900,height:900)
            generator.generateCGImageAsynchronously(for:CMTime(seconds:1.2,preferredTimescale:600)){[weak self] image,_,_ in
                guard let image else{return}
                DispatchQueue.main.async{
                    guard let self,self.posterTicket==ticket,self.old?.rate==0,self.new?.rate==0 else{return}
                    self.posters[url]=NSImage(cgImage:image,size:.zero)
                }
            }
        }
    }
    func pause(){old?.pause();new?.pause()}
    func compare(_ pair:PackTrial.Pair){
        if let old,let new {
            posterTicket=UUID();posters=[:]
            let group=DispatchGroup()
            for player in [old,new] {
                player.pause();group.enter()
                player.seek(to:.zero,toleranceBefore:.zero,toleranceAfter:.zero){_ in group.leave()}
            }
            group.notify(queue:.main){[weak self] in
                guard let self,self.old===old,self.new===new else{return}
                old.play();new.play()
            }
        }
    }
    func mark(_ note:Notification,_ pair:PackTrial.Pair) {
        guard let item=note.object as? AVPlayerItem,item===new?.currentItem else{return}
        watched.insert(pair.id)
    }
}

struct PackTrialPane:View {
    let trial:PackTrial
    let close:()->Void
    let publish:()->Void
    @StateObject private var playback=TrialPlayback()
    private func screen(_ label:String,_ player:AVPlayer?,_ file:URL)->some View{
        VStack {
            Text(label).bold()
            VideoPlayer(player:player).overlay{
                if let image=playback.posters[file] {
                    Color.black.overlay(Image(nsImage:image).resizable().scaledToFit())
                        .overlay(alignment:.bottomTrailing){
                            Image(systemName:"play.circle.fill").font(.title).foregroundStyle(.white).shadow(radius:3).padding(9)
                        }
                        .onTapGesture{playback.compare(trial.pairs[playback.group])}
                }
            }.clipShape(RoundedRectangle(cornerRadius:9))
        }
    }
    var body:some View{
        let pair=trial.pairs[playback.group]
        VStack(alignment:.leading,spacing:14){
            HStack{
                Label("三题修订对比",systemImage:"rectangle.split.2x1").font(.title2.bold())
                Spacer()
                Button("同步播放"){playback.compare(pair)}
            }
            Picker("对比题",selection:$playback.group) {
                ForEach(trial.pairs.indices,id:\.self){i in
                    Text((playback.watched.contains(trial.pairs[i].id) ? "✓ ":"")+trial.pairs[i].title).tag(i)
                }
            }.labelsHidden().pickerStyle(.segmented)
            HStack(spacing:14){
                screen("当前共享版",playback.old,pair.current)
                screen("修订草案",playback.new,pair.candidate)
            }
            Text("本机模拟布局，不展示云端提示和标杆代码的效果。").font(.callout.weight(.medium)).foregroundStyle(accent)
            Text("确认后替换共享库中的创作包。所有引用它的频道从下批开始采用新修订，已开拍的片子保持原样。")
                .font(.callout).foregroundStyle(muted)
            HStack {
                Toggle("我已看过 3 组对比，确认采用修订草案",isOn:$playback.approved)
                Spacer()
                Button("继续编辑",action:close).keyboardShortcut(.cancelAction)
                Button("更新共享包",action:publish).disabled(!playback.approved).buttonStyle(.borderedProminent)
            }.controlSize(.large)
        }.padding(22).frame(width:900,height:550).foregroundStyle(ink).background(Color.white)
            .onAppear{playback.show(pair)}
            .onChange(of:playback.group){_,_ in playback.show(pair)}
            .onReceive(NotificationCenter.default.publisher(for:.AVPlayerItemDidPlayToEndTime)){playback.mark($0,pair)}
            .onDisappear{playback.pause();playback.old=nil;playback.new=nil}
    }
}

final class ExemplarModel:ObservableObject {
    @Published private(set) var library=[JSON]()
    @Published var choosing=false
    @Published var busy=false
    @Published var selected=""
    @Published var note=""
    private var source:JSON=[:]
    func begin(_ fields:JSON,preferred:String){
        guard !busy else{return}
        note="";source=fields;library=[];selected=""
        choosing=true;busy=true
        Portal.submit(["op":"styleClone","action":"list"]){[weak self] response in
            guard let self else{return}
            self.busy=false
            guard self.choosing else{return}
            guard let rows=response["value"] as? [JSON] else{
                self.note=response["error"] as? String ?? "无法读取创作库。";return
            }
            self.library=rows.filter{$0["schemaVersion"] as? Int==2}
            self.selected=self.library.contains{$0["id"] as? String==preferred} ? preferred : (self.library.first?["id"] as? String ?? "")
            if self.library.isEmpty {self.note="尚无共享创作包。请先在频道配方中深度拆片并保存。"}
        }
    }
    func collect(){
        guard !busy,choosing,library.contains(where:{$0["id"] as? String==selected}) else{return}
        var q=source
        q["styleId"]=selected;q["op"]="styleClone";q["action"]="collect"
        busy=true
        Portal.submit(q){[weak self] response in
            guard let self else{return}
            self.busy=false
            guard let value=response["value"] as? JSON,let draft=value["draft"] as? JSON,
                  draft["id"] as? String==self.selected else{
                self.note=response["error"] as? String ?? "收藏未完成，原创作包未改动。";return
            }
            self.note="已存入修订草案。请在「复刻与创作」打开此包，载入草案并对比三题。"
            self.selected="";self.library=[]
        }
    }
}

struct ExemplarButton:View {
    let fields:JSON
    let preferred:String
    @StateObject private var model=ExemplarModel()
    var body:some View{
        Button {model.begin(fields,preferred:preferred)} label:{
            Label("收藏为创作包标杆镜",systemImage:"star")
        }.disabled(model.busy)
        .sheet(isPresented:$model.choosing) {
            VStack(alignment:.leading,spacing:14) {
                Label("收藏为创作包标杆镜",systemImage:"star").font(.title2.bold())
                Text("每包最多 8 镜，同角色只保留 1 镜。收藏写入草案，人工确认修订后才会供其他频道使用。")
                    .foregroundStyle(muted).fixedSize(horizontal:false,vertical:true)
                if !model.library.isEmpty {
                    Picker("存入",selection:$model.selected){
                        ForEach(model.library.indices,id:\.self){i in
                            let item=model.library[i]
                            Text((item["name"] as? String ?? "")+" · "+String((item["id"] as? String ?? "").suffix(6)))
                                .tag(item["id"] as? String ?? "")
                        }
                    }.disabled(model.busy)
                }
                if !model.note.isEmpty{Text(model.note).fixedSize(horizontal:false,vertical:true)}
                HStack{
                    if model.busy {ProgressView().controlSize(.small)}
                    Spacer()
                    Button("关闭"){model.choosing=false}.keyboardShortcut(.cancelAction)
                    if !model.selected.isEmpty {
                        Button("收藏到草案"){model.collect()}.buttonStyle(.borderedProminent)
                    }
                }.disabled(model.busy).controlSize(.large)
            }.padding(23).frame(width:465).interactiveDismissDisabled()
        }
    }
}
