const $ = id => document.getElementById(id)
const cm = CodeMirror($('editor'), {mode:'stex',lineNumbers:true,lineWrapping:true,tabSize:2})
pdfjsLib.GlobalWorkerOptions.workerSrc = 'worker.js'
let project, file, old, timer, saving, dirty=false, busy=false, pending=false, revision=0, zoom=1, pdf, renderId=0
async function api(op,args={}) {
  const r = await fetch('/',{method:'POST',headers:{'X-Session':document.querySelector('[name=session]').content},
    body:JSON.stringify({op,id:project?.id,file,...args})})
  if (!r.ok) throw Error('服务已断开，请重新启动')
  if (r.headers.get('Content-Type')==='application/pdf') return r.blob()
  const data = await r.json()
  if ('error' in data) throw Error(data.error)
  return data.value
}
function status(text,error='') {
  $('status').textContent=text
  $('status').style.color=error?'#bc4736':'#08775e'
  $('errors').hidden=!error
  $('errors').textContent=error
}
async function save() {
  while(saving) await saving
  while(dirty) {
    const text=cm.getValue(old.includes('\r\n')?'\r\n':'\n'), version=revision
    saving=api('save',{old,text})
    try { await saving } finally { saving=null }
    old=text
    dirty=version!==revision
    if(!dirty) $('saved').textContent='已保存'
  }
}
async function render() {
  if(!pdf)return
  const doc=pdf, id=++renderId, pages=$('pages'), nodes=[]
  for(let n=1;n<=doc.numPages;n++){
    const page=await doc.getPage(n)
    if(id!==renderId)return
    const width=Math.max(100,pages.clientWidth-42)*zoom
    const view=page.getViewport({scale:width*1.6/page.getViewport({scale:1}).width})
    const canvas=document.createElement('canvas')
    canvas.width=view.width
    canvas.height=view.height
    canvas.style.width=width+'px'
    nodes.push(canvas)
    if(n===doc.numPages){
      const y=pages.scrollTop
      pages.replaceChildren(...nodes)
      pages.scrollTop=y
    }
  }
  const observer=new IntersectionObserver(entries=>{
    for(const entry of entries) if(entry.isIntersecting){
      const canvas=entry.target
      observer.unobserve(canvas)
      doc.getPage(nodes.indexOf(canvas)+1).then(page=>page.render({
        canvasContext:canvas.getContext('2d'),
        viewport:page.getViewport({scale:canvas.width/page.getViewport({scale:1}).width})
      }).promise).catch(e=>status('预览失败',e.message))
    }
  },{root:pages,rootMargin:'600px'})
  nodes.forEach(c=>observer.observe(c))
}
async function build(){
  clearTimeout(timer)
  try {await save()} catch(e){return status('保存失败',e.message)}
  if(busy){pending=true;return}
  busy=true
  const version=revision, id=project.id
  status('编译中…')
  try {
    const blob=await api('build')
    const doc=await pdfjsLib.getDocument({data:await blob.arrayBuffer(),isEvalSupported:false}).promise
    if(id!==project.id || version!==revision){doc.destroy();return}
    pdf?.destroy()
    pdf=doc
    URL.revokeObjectURL($('download').href)
    $('download').href=URL.createObjectURL(blob)
    $('download').download=project.main.replace(/\.tex$/i,'.pdf')
    $('download').hidden=false
    await render()
    status('编译成功 · '+doc.numPages+' 页')
  }catch(e){if(id===project.id) status(pdf?'失败 · 保留上次 PDF':'编译失败',e.message)}
  finally{busy=false;if(pending){pending=false;build()}}
}
async function load(next,name){
  cm.setOption('readOnly',true)
  try{
    await save()
    const content=await api('read',{id:next.id,file:name})
    if(project!==next){
      ++renderId
      pdf?.destroy()
      pdf=null
      $('pages').replaceChildren()
      $('download').hidden=true
      $('files').replaceChildren(...next.files.map(f=>new Option(f,f)))
      $('project').textContent=next.title+' / '+next.main
    }
    project=next
    file=name
    old=content
    $('files').value=file
    cm.setValue(old)
    cm.clearHistory()
    $('saved').textContent='已打开'
    build()
  }finally{cm.setOption('readOnly',false)}
}
cm.on('change',(_,change)=>{
  ++revision
  if(change.origin==='setValue')return
  dirty=true
  $('saved').textContent='等待保存'
  status('等待编译…')
  clearTimeout(timer)
  timer=setTimeout(build,800)
})
cm.on('cursorActivity',()=>{const p=cm.getCursor();$('position').textContent='行 '+(p.line+1)+'　列 '+(p.ch+1)})
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=''}}
window.onkeydown=e=>{if((e.metaKey||e.ctrlKey)&&['Enter','s'].includes(e.key)){e.preventDefault();build()}}
$('files').onchange=()=>load(project,$('files').value).catch(e=>{$('files').value=file;status('打开失败',e.message)})
$('openFile').onclick=async()=>{try{const p=await api('open');if(p)await load(p,p.main)}catch(e){status('打开失败',e.message)}}
$('compile').onclick=build
for(const [id,d] of [['plus',.1],['minus',-.1]])$(id).onclick=()=>{
  zoom=Math.max(.5,Math.min(2,zoom+d))
  $('zoom').textContent=Math.round(zoom*100)+'%'
  render()
}
function material(){
  $('source').value=$('task').selectedIndex?$('errors').textContent:cm.getSelection()
  $('answer').value=''
  $('apply').disabled=true
  $('ask').disabled=!$('source').value
  $('source').placeholder=$('task').selectedIndex?'暂无错误日志':'请先在编辑器中选中一段文字'
}
$('task').onchange=material
$('ai').onclick=()=>{
  $('task').selectedIndex=(!cm.somethingSelected()&&!$('errors').hidden)?1:0
  material()
  $('panel').showModal()
}
$('closePanel').onclick=()=>$('panel').close()
$('ask').onclick=async()=>{
  const question=['task','instruction','source'].map(id=>$(id).value).join('\n')
  for(const id of ['task','ask','closePanel','apply'])$(id).disabled=true
  $('panel').oncancel=e=>e.preventDefault()
  $('answer').value='正在请求 Codex…'
  try{
    $('answer').value=await api('ai',{prompt:question})
    $('apply').disabled=!!$('task').selectedIndex
  }catch(e){$('answer').value=e.message}
  finally{
    for(const id of ['task','ask','closePanel'])$(id).disabled=false
    $('panel').oncancel=null
  }
}
$('apply').onclick=()=>{cm.replaceSelection($('answer').value);$('panel').close();cm.focus()}
api('demo').then(p=>load(p,p.main)).catch(e=>status('启动失败',e.message))
