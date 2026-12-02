import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowDownToLine, ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight, ClipboardCopy, Columns2, Cpu, FileText, FolderOpen, Info, Languages, LoaderCircle, Maximize, Minus, Monitor, Plus, ShieldCheck, Trash2, Type, Upload, X } from "lucide-react";

const SAMPLE = {id:"sample", name:"The ocean in layers.pdf", total:2, originals:2, completed:2, status:"done"};
const lang = {en:"英語", ja:"日本語"};
const storageKey = "folio-pdf-v1";

async function api(url, options) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "通信に失敗しました。");
    error.status = response.status;
    throw error;
  }
  return data;
}

function Header({page, health, selectedModel, onModelChange}) {
  return <header className="top"><div className="header-inner">
    <a className="brand" href="/" aria-label="Fumi ホーム"><img src="/static/fumi.svg" alt=""/>Fumi</a>
    <nav aria-label="翻訳モード">
      <a href="/" className={page==="pdf"?"selected":""} aria-current={page==="pdf"?"page":undefined}><FileText/>PDF翻訳</a>
      <a href="/text" className={page==="text"?"selected":""} aria-current={page==="text"?"page":undefined}><Languages/>テキスト翻訳</a>
    </nav>
    <div className="model-control">
      {health?.legacy ? <a className="secondary" href={"http://127.0.0.1:8766"+location.pathname}>モデル選択版を開く</a> :
        <><label htmlFor="translation-model"><Cpu size={16}/>翻訳モデル</label>
          <div className="model-select"><select id="translation-model" value={selectedModel} disabled={!health?.installed} onChange={e=>onModelChange(e.target.value)}>
            {!health?.installed&&<option value="">{health?"モデルを利用できません":"読み込み中…"}</option>}
            {health?.models?.map(item=><option key={item.id} value={item.id} disabled={!item.installed}>{item.label}{item.installed?"":"（未導入）"}</option>)}
          </select><ChevronDown size={15}/></div></>}
    </div>
  </div></header>;
}

function PageTitle({title, children, text=false}) {
  return <div className="page-title"><div><h1>{title}</h1><p>{children}</p></div>
    <div className="direction"><Languages size={17}/> {text?"日本語・英語":"英語"}{!text&&<><ArrowRight size={14}/>日本語</>}</div>
  </div>;
}

function DropZone({onFile, busy, disabled}) {
  const input = useRef(null), depth = useRef(0);
  const [over,setOver] = useState(false);
  return <section className={"dropzone "+(over?"over":"")} aria-label="PDFのアップロード"
    onDragEnter={e=>{e.preventDefault();depth.current++;setOver(true);}}
    onDragOver={e=>e.preventDefault()}
    onDragLeave={e=>{e.preventDefault();if(--depth.current<=0){depth.current=0;setOver(false);}}}
    onDrop={e=>{e.preventDefault();depth.current=0;setOver(false);if(e.dataTransfer.files[0]&&!busy&&!disabled)onFile(e.dataTransfer.files[0]);}}>
    <div className="drop-main"><div className="file-art" aria-hidden="true"><div className="back-sheet"/><div className="front-sheet"><i/><span>PDF</span><b/></div><div className="cloud"><Upload size={15}/></div></div>
    <div><h2>PDFをドラッグ＆ドロップ</h2><p>英語のPDFファイル・最大100 MB</p></div></div>
    <input ref={input} type="file" disabled={disabled||busy} accept=".pdf,application/pdf" className="visually-hidden" tabIndex="-1" aria-label="英語のPDFを選択" onChange={e=>{if(e.target.files[0])onFile(e.target.files[0]);e.target.value="";}}/>
    <button className="primary" disabled={disabled||busy} onClick={()=>input.current.click()}>{busy?<LoaderCircle className="spin"/>:<FolderOpen/>}{busy?"読み込み中":"ファイルを選択"}</button>
  </section>;
}

function ToolButton({label,children,...props}) {
  return <button className="tool" aria-label={label} title={label} {...props}>{children}</button>;
}

function Notice({children,onClose}) {
  return <div className="notice" role="alert"><Info size={18}/><span>{children}</span>{onClose&&<ToolButton label="閉じる" onClick={onClose}><X/></ToolButton>}</div>;
}

function storedJob() {
  try {
    const item=JSON.parse(sessionStorage.getItem(storageKey));
    if (item && /^[a-f0-9]{32}$/.test(item.id)) return item;
  } catch {}
  return SAMPLE;
}

function StatusLine({doc,onCancel}) {
  const status=doc.status;
  if(status==="error")return <Notice>{doc.error}</Notice>;
  if(status==="cancelled")return <div className="job-status">翻訳を中止しました。</div>;
  if(status!=="working")return null;
  const label={queued:"順番を待っています",preview:"原文のページを読み込み中",reading:"テキストと図版を読み取り中",translating:"日本語に翻訳中",saving:"日本語PDFを保存中"}[doc.phase];
  return <div className="job-status"><LoaderCircle className="spin" size={16}/><span role="status">{label}{doc.current>0&&` · ${doc.current} / ${doc.total} ページ`}{doc.regions>0&&doc.phase==="translating"&&`（${doc.region+1} / ${doc.regions} 区画）`}</span><button onClick={onCancel}>中止</button></div>;
}

function PdfPage({selectedModel}) {
  const [doc,setDoc]=useState(storedJob),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const [page,setPage]=useState(1),[zoom,setZoom]=useState(100),[mobilePane,setMobilePane]=useState("source");
  const [expanded,setExpanded]=useState(false);
  const paperArea=useRef(null),loadIndex=useRef(0);
  const sample=doc.id==="sample";
  const assets=sample?"/static/sample":"/api/pdf/"+doc.id;
  useEffect(()=>{
    if(sample)return;
    let active=true,timer;
    async function poll(){
      try{
        const next=await api("/api/pdf/"+doc.id);
        if(!active)return;
        setDoc(prev=>({...prev,...next}));
        if(next.status==="working")timer=setTimeout(poll,850);
      }catch(err){
        if(!active)return;
        if(err.status===404){sessionStorage.removeItem(storageKey);setDoc(SAMPLE);setPage(1);setError("前回のPDFの保存期間が終了しました。もう一度選択してください。");}
        else{setError("サーバーに接続できません。再接続しています。");timer=setTimeout(poll,2500);}
      }
    }
    poll();
    return ()=>{active=false;clearTimeout(timer);};
  },[doc.id]);
  useEffect(()=>{if(paperArea.current)paperArea.current.scrollTop=0;},[page,doc.id]);
  useEffect(()=>{
    if(!expanded)return;
    const key=e=>{if(e.key==="Escape")setExpanded(false);};
    document.addEventListener("keydown",key);document.body.classList.add("expanded-view");
    return ()=>{document.removeEventListener("keydown",key);document.body.classList.remove("expanded-view");};
  },[expanded]);
  async function upload(file) {
    if(busy||!selectedModel)return;
    setError("");
    if(file.size>100*1024*1024||file.size===0){setError("空でない100 MB以下のPDFを選択してください。");return;}
    const seq=++loadIndex.current;
    setBusy(true);
    try{
      const next=await api("/api/pdf",{method:"POST",headers:{"Content-Type":"application/pdf","X-Folio-Model":selectedModel},body:file});
      if(seq!==loadIndex.current)return;
      if(!sample&&doc.status==="working")api(assets,{method:"DELETE"}).catch(()=>{});
      const fresh={...next,name:file.name,total:0,originals:0,completed:0,status:"working",phase:"queued"};
      sessionStorage.setItem(storageKey,JSON.stringify(fresh));setDoc(fresh);setPage(1);setZoom(100);setMobilePane("source");
    }catch(err){setError(err.message);}
    finally{setBusy(false);}
  }
  async function cancel(){try{await api(assets,{method:"DELETE"});setDoc(prev=>({...prev,status:"cancelled"}));}catch(err){setError(err.message);}}
  const turn=delta=>setPage(p=>Math.max(1,Math.min(doc.total||1,p+delta)));
  const downloadName=(doc.name||"document").replace(/\.pdf$/i,"")+".ja.pdf";
  return <>
    <PageTitle title="PDF翻訳">英語のPDFを日本語に翻訳し、原文と並べて読めます。</PageTitle>
    <DropZone onFile={upload} busy={busy} disabled={!selectedModel}/>
    {error&&<Notice onClose={()=>setError("")}>{error}</Notice>}
    <section className={"viewer "+(expanded?"expanded":"")} aria-label="対訳ビューア">
      <div className="viewer-heading"><div className="title-with-icon"><Columns2/><h2>対訳ビューア</h2></div>
        {doc.status==="done"?<a className="secondary download" href={assets+"/translated.pdf"} download={downloadName}><ArrowDownToLine/>訳文PDFを保存</a>:<button className="secondary download" disabled><ArrowDownToLine/>訳文PDFを保存</button>}
      </div>
      <div className="workspace">
        <div className="toolbar">
          <div className="file-info"><FileText/><span title={doc.name}>{doc.name}</span>{sample?<small>サンプル</small>:doc.model&&<small>翻訳モデル · {doc.model.toUpperCase()}</small>}</div>
          <div className="toolgroup"><div className="pagination"><ToolButton label="前のページ" disabled={page===1} onClick={()=>turn(-1)}><ChevronLeft/></ToolButton><span>{page} <em>/</em> {doc.total||"–"}</span><ToolButton label="次のページ" disabled={page>=(doc.total||1)} onClick={()=>turn(1)}><ChevronRight/></ToolButton></div><i className="divider"/>
          <div className="zoom"><ToolButton label="縮小" disabled={zoom<=100} onClick={()=>setZoom(z=>z-25)}><Minus/></ToolButton><span>{zoom}%</span><ToolButton label="拡大" disabled={zoom>=250} onClick={()=>setZoom(z=>z+25)}><Plus/></ToolButton></div><i className="divider"/><ToolButton label={expanded?"拡大表示を終了":"ビューアを広げる"} aria-pressed={expanded} onClick={()=>setExpanded(!expanded)}>{expanded?<X/>:<Maximize/>}</ToolButton></div>
        </div>
        <StatusLine doc={doc} onCancel={cancel}/>
        {doc.unread_pages?.length>0&&<div className="job-status"><Info size={16}/><span>{doc.unread_pages.join("、")}ページは画像内の文字を検出できなかったため、原文のまま表示しています。</span></div>}
        <div className="mobile-tabs"><button className={mobilePane==="source"?"current":""} onClick={()=>setMobilePane("source")}>英語の原文</button><button className={mobilePane==="result"?"current":""} onClick={()=>setMobilePane("result")}>日本語訳</button></div>
        <div className="paper-scroll" ref={paperArea}>
          <div className={"spreads mobile-"+mobilePane} style={{width:zoom+"%"}}>
            {["source","result"].map((side,i)=>{
              const ready=page<=(i?doc.completed:doc.originals);
              return <div className={"paper-pane "+side} key={side}>
                <div className="pane-heading"><span className="code">{i?"JA":"EN"}</span><b>{i?"日本語訳":"原文"}</b><span className="pane-lang">{i?"Japanese":"English"}</span></div>
                {ready?<img className="paper" src={assets+"/"+side+"-"+page+".png"} alt={`${i?"日本語訳":"英語の原文"} ${page}ページ`}/>:<div className="waiting">{doc.status==="working"?<><LoaderCircle className="spin"/>{i?"翻訳後に表示されます":"原文を読み込み中"}</>:<><FileText/>このページを表示できません</>}</div>}
              </div>;
            })}
          </div>
        </div>
      </div>
    </section>
  </>;
}

function TextPage({selectedModel}){
  const [text,setText]=useState(""),[source,setSource]=useState("auto"),[output,setOutput]=useState(""),[direction,setDirection]=useState(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(""),[copied,setCopied]=useState(false),[composing,setComposing]=useState(false);
  const seq=useRef(0),abort=useRef(null),timer=useRef(null),copyTimer=useRef(null),input=useRef(null);
  const guessed=source==="auto"?(/[ぁ-ゖァ-ヺｦ-ﾟ々〆〇一-鿿\u{20000}-\u{2FFFF}]/u.test(text)?"ja":"en"):source;
  const target=direction?.target||(guessed==="en"?"ja":"en");
  const run=useCallback(async()=>{
    clearTimeout(timer.current);
    if(!text.trim()||!selectedModel)return;
    const id=++seq.current;
    abort.current?.abort();
    const controller=new AbortController();abort.current=controller;
    setBusy(true);setError("");setCopied(false);
    try{
      const res=await api("/api/translate",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text,source,model:selectedModel}),signal:controller.signal});
      if(id===seq.current){setOutput(res.text);setDirection(res);}
    }catch(err){if(id===seq.current&&err.name!=="AbortError")setError(err.message);}
    finally{if(id===seq.current)setBusy(false);}
  },[text,source,selectedModel]);
  useEffect(()=>{
    ++seq.current;abort.current?.abort();setBusy(false);setOutput("");setError("");setDirection(null);setCopied(false);
    if(text.trim()&&!composing)timer.current=setTimeout(run,900);
    return ()=>{clearTimeout(timer.current);abort.current?.abort();};
  },[run,composing]);
  useEffect(()=>()=>clearTimeout(copyTimer.current),[]);
  async function copy(){
    try{await navigator.clipboard.writeText(output);setCopied(true);clearTimeout(copyTimer.current);copyTimer.current=setTimeout(()=>setCopied(false),1800);}
    catch{setError("クリップボードにアクセスできません。訳文を選択してコピーしてください。");}
  }
  return <><PageTitle title="テキスト翻訳" text>文章を貼り付けると、日本語と英語を自動で判定して翻訳します。</PageTitle>
    <div className="text-workspace">
      <section className="editor"><div className="editor-head"><div><span className="editor-icon"><Type/></span><h2>原文</h2></div><label><span className="visually-hidden">入力言語</span><select value={source} onChange={e=>setSource(e.target.value)}><option value="auto">言語を自動判定</option><option value="en">英語</option><option value="ja">日本語</option></select></label></div>
        <textarea aria-label="翻訳する文章" ref={input} maxLength={50000} placeholder="翻訳する文章を入力、またはペースト…" value={text} onChange={e=>setText(e.target.value)} onCompositionStart={()=>setComposing(true)} onCompositionEnd={()=>setComposing(false)} onKeyDown={e=>{if((e.metaKey||e.ctrlKey)&&e.key==="Enter"&&!busy&&!e.nativeEvent.isComposing){e.preventDefault();run();}}}/>
        <div className="editor-bottom"><span>{text.length.toLocaleString()} / 50,000</span><ToolButton label="原文を消去" disabled={!text} onClick={()=>{setText("");input.current?.focus();}}><Trash2/></ToolButton></div>
      </section>
      <section className="editor output"><div className="editor-head"><div><span className="editor-icon"><Languages/></span><h2>訳文</h2></div><span className="target">{text.trim()?lang[target]:"翻訳先を自動判定"}</span></div>
        <div className={"result-text "+(!output?"placeholder":"")} aria-live="polite" lang={target}>{output||(busy?<span className="working"><LoaderCircle className="spin"/>翻訳しています…</span>:"ここに訳文が表示されます。")}</div>
        <div className="editor-bottom"><span>{text.trim()&&source==="auto"&&`${lang[direction?.source||guessed]}を検出`}</span><button className="copy" disabled={!output} onClick={copy}>{copied?<Check/>:<ClipboardCopy/>}{copied?"コピーしました":"訳文をコピー"}</button></div>
      </section>
    </div>
    <div className="translate-action"><span><Monitor/>このMacのPLaMoで翻訳します</span><button className="primary" disabled={busy||!text.trim()||composing||!selectedModel} onClick={run}>{busy?<LoaderCircle className="spin"/>:<Languages/>}{busy?"翻訳中":"翻訳する"}</button></div>
    {error&&<Notice>{error}</Notice>}
  </>;
}

function App(){
  const page=location.pathname==="/text"?"text":"pdf";
  const [health,setHealth]=useState(null);
  const [selectedModel,setSelectedModel]=useState("");
  const [connectionError,setConnectionError]=useState("");
  useEffect(()=>{
    api("/api/health").then(data=>{
      if(!data.models && data.installed && data.model==="PLaMo 3 Translate 31B"){
        // A PDF already running on the earlier server can finish in this tab.
        setHealth({...data,legacy:true});setSelectedModel("31b");return;
      }
      let preferred;
      try {preferred=localStorage.getItem("folio-model");} catch {}
      setSelectedModel(data.models?.some(m=>m.installed&&m.id===preferred)?preferred:(data.default_model||""));
      setHealth(data);
    }).catch(()=>{setHealth({installed:false});setConnectionError("モデル一覧を取得できませんでした。サーバーを確認して、ページを再読み込みしてください。");});
  },[]);
  function changeModel(id){
    setSelectedModel(id);
    try {localStorage.setItem("folio-model",id);} catch {}
  }
  useEffect(()=>{document.title=(page==="text"?"テキスト翻訳":"PDF翻訳")+" | Fumi";},[page]);
  return <><Header page={page} health={health} selectedModel={selectedModel} onModelChange={changeModel}/><main>
    {connectionError&&<Notice>{connectionError}</Notice>}
    {page==="pdf"?<PdfPage selectedModel={selectedModel}/>:<TextPage selectedModel={selectedModel}/>}
  </main><footer><span><ShieldCheck/>ファイルと文章は、このMac内で処理されます。</span><span>Built with PLaMo</span></footer></>;
}

createRoot(document.getElementById("root")).render(<App/>);
