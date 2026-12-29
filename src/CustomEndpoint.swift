import Foundation
import Darwin

extension Direct {
    // Never place a text-model credential in the service namespace used for media, feeds or OAuth.
    static func validatedCustomAddress(_ raw:String) -> String? {
        var base=raw.trimmingCharacters(in:CharacterSet(charactersIn:" "))
        while base.hasSuffix("/") {base.removeLast()}
        guard (1...180).contains(base.utf8.count),
              base.range(of:#"^https?://[a-zA-Z0-9.\-:\[\]]+(?:/[a-zA-Z0-9._~:/+,=\-]*)?\z"#,options:.regularExpression) != nil,
              let url=URLComponents(string:base),let scheme=url.scheme,let host=url.host?.lowercased(),
              !host.isEmpty,url.user==nil,url.password==nil,url.query==nil,url.fragment==nil,
              !url.path.contains("//"),!url.path.split(separator:"/").contains(where:{$0=="." || $0==".."}) else{return nil}
        let authority=base.dropFirst(scheme.count+3).prefix(while:{$0 != "/"})
        let port=url.port
        guard authority.lowercased()==host+(port.map{":"+String($0)} ?? ""),
              port.map({(1...65535).contains($0)}) ?? true else{return nil}
        if scheme=="http",Package.env["ORYN_TEST_LOOPBACK"]=="1",host=="127.0.0.1",port != nil {return base}
        guard scheme=="https",publicHost(host) else{return nil}
        let normalized="https://"+host+(port.flatMap{$0==443 ? nil:":"+String($0)} ?? "")+url.path
        let reserved=(urls+[voiceService,creativeService,oauthService,tikhubService]).compactMap{URLComponents(string:$0)?.host}
        guard !reserved.contains(where:{host==$0 || host.hasPrefix($0+".")}) else{return nil}
        return normalized
    }
    private static func publicHost(_ host:String)->Bool {
        if host.hasPrefix("[") && host.hasSuffix("]"){
            var value=in6_addr()
            guard inet_pton(AF_INET6,String(host.dropFirst().dropLast()),&value)==1 else{return false}
            let bytes=withUnsafeBytes(of:value){Array($0)}
            guard bytes[0] & 0xe0 == 0x20,!bytes.starts(with:[0x20,0x02]),
                  !bytes.starts(with:[0x20,0x01,0x0d,0xb8]),!bytes.starts(with:[0x3f,0xff]) else{return false}
            return !(bytes[0]==0x20 && bytes[1]==1 && bytes[2]<2)
        }
        var ip=in_addr()
        if inet_aton(host,&ip)==1 {
            let value=UInt32(bigEndian:ip.s_addr)
            let octets=[24,16,8,0].map{Int((value >> $0) & 255)}
            guard host==octets.map(String.init).joined(separator:".") else{return false}
            let a=octets[0],b=octets[1],c=octets[2]
            return !(a==0 || a==10 || a==127 || a>=224 || (a==100 && (64...127).contains(b))
              || (a==169 && b==254) || (a==172 && (16...31).contains(b))
              || (a==192 && (b==168 || b==0 && (c==0 || c==2) || b==88 && c==99))
              || (a==198 && (b==18 || b==19 || b==51 && c==100))
              || (a==203 && b==0 && c==113))
        }
        let names=host.components(separatedBy:".")
        guard names.count>1,let tld=names.last,
              !["local","localhost","internal","invalid"].contains(tld),
              tld.first?.isLetter==true else{return false}
        return names.allSatisfy{$0.range(of:#"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\z"#,options:.regularExpression) != nil}
    }
}
