import { useEffect, useRef, useState } from "react";
import { DEFAULT_PROJECT_ICON, EMOJI_CATEGORIES, isEmojiIcon } from "../lib/presentation";

export type ProjectDialogValue={mode:"create"|"edit";id:string;groupId:string|null;title:string;icon:string};
type Props={value:ProjectDialogValue;onChange:(value:ProjectDialogValue)=>void;onCancel:()=>void;onConfirm:()=>void};

export default function ProjectDialog({value,onChange,onCancel,onConfirm}:Props){
  const [pickerOpen,setPickerOpen]=useState(false);
  const [customIcon,setCustomIcon]=useState("");
  const triggerRef=useRef<HTMLButtonElement>(null);
  const nameRef=useRef<HTMLInputElement>(null);
  const validName=value.title.trim().length>0;
  const validIcon=isEmojiIcon(value.icon);
  const validCustom=isEmojiIcon(customIcon);

  useEffect(()=>{nameRef.current?.focus()},[]);
  useEffect(()=>{
    const onKey=(event:KeyboardEvent)=>{
      if(event.key!=="Escape")return;
      if(pickerOpen){event.stopPropagation();setPickerOpen(false);setTimeout(()=>triggerRef.current?.focus(),0)}else onCancel();
    };
    window.addEventListener("keydown",onKey,true);return()=>window.removeEventListener("keydown",onKey,true);
  },[pickerOpen,onCancel]);

  const choose=(icon:string)=>{onChange({...value,icon:icon.trim()});setPickerOpen(false);setCustomIcon("");setTimeout(()=>triggerRef.current?.focus(),0)};
  const submit=()=>{if(validName&&validIcon)onConfirm()};

  return <div className="overlay" role="presentation">
    <section className="panel projectdialog" role="dialog" aria-modal="true" aria-labelledby="project-dialog-title">
      <div className="modalhead"><h2 id="project-dialog-title">{value.mode==="create"?"新建项目":"编辑项目"}</h2><button className="iconbtn" onClick={onCancel} aria-label="关闭项目弹窗">×</button></div>
      <label className="fld"><span>项目名称</span><span className="projectnamefield">
        <button ref={triggerRef} className="emojitrigger" type="button" aria-label={`选择项目图标，当前为 ${value.icon||DEFAULT_PROJECT_ICON}`} aria-haspopup="dialog" aria-expanded={pickerOpen} onClick={()=>setPickerOpen(open=>!open)}>{value.icon||DEFAULT_PROJECT_ICON}</button>
        <input ref={nameRef} value={value.title} onChange={event=>onChange({...value,title:event.target.value})} onKeyDown={event=>{if(event.key==="Enter"&&!pickerOpen)submit()}} placeholder="输入项目名称" aria-required="true" />
      </span></label>
      {pickerOpen&&<section className="emojipicker" role="dialog" aria-label="选择项目 Emoji">
        <div className="emojiscroll">
          {EMOJI_CATEGORIES.map(category=><div className="emojicategory" key={category.name}><h3>{category.name}</h3><div className="emojigrid">{category.items.map(icon=><button type="button" key={icon} className={value.icon===icon?"selected":""} aria-label={`选择图标 ${icon}`} aria-pressed={value.icon===icon} onClick={()=>choose(icon)}>{icon}</button>)}</div></div>)}
        </div>
        <div className="customemoji"><label><span>自定义 Emoji</span><input value={customIcon} onChange={event=>setCustomIcon(event.target.value)} placeholder="粘贴一个 Emoji" aria-invalid={customIcon.length>0&&!validCustom}/></label><button type="button" className="secondary" disabled={!validCustom} onClick={()=>choose(customIcon)}>使用</button></div>
        {customIcon.length>0&&!validCustom&&<p className="fielderror" role="alert">请输入一个完整 Emoji，不能使用文字或多个图标。</p>}
      </section>}
      <div className="modalactions"><button className="secondary" onClick={onCancel}>取消</button><button className="primary" disabled={!validName||!validIcon} onClick={submit}>{value.mode==="create"?"创建项目":"保存修改"}</button></div>
    </section>
  </div>
}
