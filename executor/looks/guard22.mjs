// StageKit 3.0. The native helper parses the UTF-8 source
// without evaluating the scene. AST tokens (not raw words in
// comments, strings or template text) implement the guard_2_0 policy.
// BEGIN PORTABLE
const forbidden22 = new Set(('fetch XMLHttpRequest WebSocket EventSource window document globalThis self eval Function import require localStorage sessionStorage indexedDB navigator location webkit parent top frames postMessage constructor __proto__ prototype setTimeout setInterval importScripts Worker SharedWorker requestAnimationFrame process module exports Deno Bun child_process arguments caller callee call apply bind this global Reflect Proxy Symbol WebAssembly RegExp Date performance random Object ArrayBuffer SharedArrayBuffer Atomics MessageChannel open history Image Audio URL confirm prompt queueMicrotask crypto atob btoa new Promise ctx canvas renderShape valueOf toString toJSON then').split(' '))
function insist22(ok, message = '不支持该语法，请使用局部函数与舞台绘制接口') {
  if (!ok) throw Error(message)
}
function prepareScene22(source) {
  // Size and UTF-8 are bounded by the native reader before parsing.
  const program=parse(source,{sourceType:'module',plugins:[],attachComment:false}).program
  const entry=program.body[0], fn=entry?.type==='ExportNamedDeclaration'?entry.declaration:entry
  insist22(program.body.length===1 && !program.directives.length && fn?.type==='FunctionDeclaration' &&
    fn.id?.name==='createScene' && fn.params.length===2 && fn.params[0].name==='kit' && fn.params[1].name==='spec',
    '只提交一个 export function createScene(kit, spec)，辅助函数放在入口内')
  const safe=name=> {
    insist22(typeof name==='string' && !forbidden22.has(name) && !name.startsWith('__'),'禁止使用标识符 '+String(name).slice(0,36))
  }
  let inspected=0
  // Reduce only primitive constants. No execution, getters or coercion of
  // user objects. Mutable counters must never be treated as fixed loop bounds.
  const fixed=new WeakSet()
  const bounded=value=>{
    insist22(String(value).length<=512,'拼接文字过长')
    return value
  }
  function constant(n,s,depth=0,stable=false){
    insist22(++inspected<=50000,'标签表达式过于复杂')
    if(!n || depth>24)return
    const fold=expr=>constant(expr,s,depth+1,stable)
    if(['StringLiteral','NumericLiteral','BooleanLiteral'].includes(n.type))return n.value
    if(n.type==='Identifier'){
      const init=s.get(n.name)
      if(init && (!stable || fixed.has(init)))return fold(init)
    }
    if(n.type==='TemplateLiteral'){
      let text=n.quasis[0].value.cooked
      for(let j=0;j<n.expressions.length;j++){
        const part=fold(n.expressions[j])
        if(part===undefined)return
        text=bounded(text+part+n.quasis[j+1].value.cooked)
      }
      return text
    }
    if(n.type==='UnaryExpression'){
      const x=fold(n.argument)
      if(x===undefined)return
      switch(n.operator){case '!':return !x;case '+':return +x;case '-':return -x;case '~':return ~x;case 'typeof':return typeof x}
    }
    if(n.type==='BinaryExpression'||n.type==='LogicalExpression'){
      const x=fold(n.left),y=fold(n.right)
      if(n.operator==='||' && x)return x
      if(x===undefined || y===undefined)return
      switch(n.operator){
        case '+':return bounded(x+y);case '-':return x-y;case '*':return x*y
        case '/':return x/y;case '%':return x%y;case '**':return x**y
        case '===':return x===y;case '!==':return x!==y;case '==':return x==y;case '!=':return x!=y
        case '<':return x<y;case '<=':return x<=y;case '>':return x>y;case '>=':return x>=y
        case '&&':return x&&y;case '||':return x||y;case '??':return x??y
        case '|':return x|y;case '&':return x&y;case '^':return x^y
        case '<<':return x<<y;case '>>':return x>>y;case '>>>':return x>>>y
      }
    }
    if(n.type==='ConditionalExpression'){
      const test=fold(n.test)
      if(test!==undefined)return fold(test?n.consequent:n.alternate)
    }
  }
  const readKey=n=>{
    insist22(n && !n.computed && ['Identifier','StringLiteral'].includes(n.key?.type),'对象只能使用固定字段')
    const k=n.key.name??n.key.value
    safe(k);return k
  }
  function declare(n,s,init){
    if(n.type==='Identifier'){safe(n.name);s.set(n.name,init);return}
    if(n.type==='ObjectPattern')return n.properties.forEach(p=>{readKey(p);declare(p.value,s)})
    if(n.type==='ArrayPattern')return n.elements.forEach(e=>{if(e)declare(e,s)})
    if(n.type==='AssignmentPattern'){declare(n.left,s);walk(n.right,s);return}
    insist22(false)
  }
  const brackets=[]
  let nodes=0
  function walk(n,s) {
    if(!n)return
    insist22(++nodes<=12000,'场景过于复杂')
    const go=child=>walk(child,s)
    switch(n.type){
      case 'Identifier':
        safe(n.name)
        insist22(s.has(n.name),'不能引用场景之外的变量 '+n.name)
        break
      case 'StringLiteral':
        insist22(!/^#(?:[a-fA-F0-9]{3,4}|[a-fA-F0-9]{6}|[a-fA-F0-9]{8})$|^(?:rgba?|hsla?)\(/i.test(n.value),'请用 kit 色板，避免写死世界颜色')
        break
      case 'NullLiteral': case 'BooleanLiteral': case 'EmptyStatement': break
      case 'NumericLiteral':insist22(Number.isFinite(n.value));break
      case 'FunctionDeclaration':case 'FunctionExpression':case 'ArrowFunctionExpression':{
        insist22(!n.async && !n.generator)
        const scope=new Map(s)
        if(n.id)declare(n.id,scope)
        for(const p of n.params)declare(p,scope)
        walk(n.body,scope);break
      }
      case 'BlockStatement':{
        const scope=new Map(s)
        for(const stmt of n.body)if(stmt.type==='FunctionDeclaration')declare(stmt.id,scope)
        for(const stmt of n.body)walk(stmt,scope)
        break
      }
      case 'VariableDeclaration':
        for(const row of n.declarations){go(row.init);if(n.kind==='const' && row.init)fixed.add(row.init);declare(row.id,s,row.init)}
        break
      case 'ExpressionStatement':go(n.expression);break
      case 'ReturnStatement':go(n.argument);break
      case 'UnaryExpression':insist22(['!','+','-','~','typeof','void'].includes(n.operator));go(n.argument);break
      case 'UpdateExpression':insist22(n.argument.type==='Identifier');go(n.argument);break
      case 'BinaryExpression': case 'LogicalExpression':
        insist22(!['in','instanceof'].includes(n.operator));go(n.left);go(n.right);break
      case 'AssignmentExpression':
        insist22(n.left.type==='Identifier'||(n.left.type==='MemberExpression' && n.left.object.type==='Identifier' &&
          !['Math','kit','spec'].includes(n.left.object.name)),'只能修改局部变量、数组项和绘制回调')
        go(n.left);go(n.right);break
      case 'IfStatement':case 'ConditionalExpression':
        go(n.test);go(n.consequent);go(n.alternate);break
      case 'ArrayExpression':n.elements.forEach(go);break
      case 'ObjectExpression':
        for(const p of n.properties){
          insist22(p.type==='ObjectProperty')
          readKey(p)
          go(p.value)
        }
        break
      case 'MemberExpression':
        go(n.object)
        if(n.computed){
          // Brackets index arrays only. Numeric coercion applies even if a
          // later assignment changes a loop variable to a string.
          insist22(n.property.type!=='StringLiteral' && n.property.type!=='TemplateLiteral','仅允许数值下标')
          go(n.property);brackets.push([n.property.start,n.property.end])
        }else safe(n.property.name)
        break
      case 'CallExpression':{
        const method=n.callee.property?.name||n.callee.name
        if(method==='svgPath'||method==='flowParticles'){
          const path=constant(n.arguments[0],s,0,true)
          if(typeof path==='string')path30(path)
        }
        go(n.callee);n.arguments.forEach(go);break
      }
      case 'TemplateLiteral':n.expressions.forEach(go);break
      case 'ForStatement': case 'WhileStatement': case 'DoWhileStatement':{
        const scope=new Map(s)
        walk(n.init,scope)
        insist22(n.test && ['Identifier','BinaryExpression','LogicalExpression','UpdateExpression','UnaryExpression'].includes(n.test.type) &&
          !constant(n.test,scope,0,true) && !(n.test.type==='LogicalExpression' && n.test.operator==='||' && constant(n.test.right,scope,0,true)),'循环必须有明确退出条件，禁止 while(true) 或 for(;;)')
        walk(n.test,scope);walk(n.update,scope);walk(n.body,scope);break
      }
      case 'ForOfStatement':{
        insist22(!n.await && n.left.type==='VariableDeclaration')
        const scope=new Map(s);go(n.right);walk(n.left,scope);walk(n.body,scope);break
      }
      case 'BreakStatement':case 'ContinueStatement':insist22(!n.label);break
      case 'SwitchStatement':
        go(n.discriminant);for(const entry of n.cases){go(entry.test);entry.consequent.forEach(go)}break
      default:throw Error('不支持的场景语法 '+n.type)
    }
  }
  walk(fn,new Map([['Math'],['undefined'],['NaN'],['Infinity']]))
  let body=source.slice(fn.start,fn.end)
  const insert=brackets.flatMap(([a,b])=>[[a,'+('],[b,')']])
  for(const [pos,token] of insert.sort((a,b)=>b[0]-a[0])){
    const i=pos-fn.start;body=body.slice(0,i)+token+body.slice(i)
  }
  return body
}
// END PORTABLE
