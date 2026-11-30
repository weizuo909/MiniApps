import {DndContext,DragOverlay,KeyboardSensor,PointerSensor,closestCenter,pointerWithin,useDroppable,useSensor,useSensors} from '@dnd-kit/core';
import type {CollisionDetection} from '@dnd-kit/core';
import {SortableContext,sortableKeyboardCoordinates,useSortable} from '@dnd-kit/sortable';
import {CSS} from '@dnd-kit/utilities';
import {CSSProperties,MouseEvent,RefObject,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import type {BranchColorKey,Doc,Project,ProjectGroup} from '../types';
import {descendantGroupIds,flattenProjectTree,TreeDropTarget,TreeItemRef} from '../lib/projectTree';

type Props={
  project:Project;activeDocumentId?:string;
  onSelectDocument:(id:string)=>void;onToggleGroup:(id:string)=>void;
  onAddDocument:(groupId:string)=>void;onAddGroup:(parentGroupId:string)=>void;
  onRenameGroup:(group:ProjectGroup)=>void;onCopyGroup:(id:string)=>void;onDeleteGroup:(id:string)=>void;
  onMove:(active:TreeItemRef,target:TreeDropTarget)=>void;
};

const itemId=(kind:'group'|'doc',id:string)=>kind+':'+id;
const beforeId=(kind:'group'|'doc',id:string)=>'before:'+kind+':'+id;
function decodeItem(value:string):TreeItemRef|null{const [kind,...rest]=value.split(':');return (kind==='group'||kind==='doc')&&rest.length?{kind,id:rest.join(':')}:null}
function decodeTarget(value:string):TreeDropTarget|null{
  if(value==='drop:root')return {mode:'inside',kind:'root'};
  if(value.startsWith('before:')){const [,kind,...rest]=value.split(':');return (kind==='group'||kind==='doc')?{mode:'before',kind,id:rest.join(':')}:null}
  const item=decodeItem(value);return item?{mode:item.kind==='group'?'inside':'before',kind:item.kind,id:item.id}:null;
}
function Icon({kind}:{kind:'folder'|'plus'|'more'|'pencil'|'copy'|'trash'|'chevron'|'grip'}){
  const path={folder:'M2.5 4.5h4l1.3 1.4h5.7v6.6h-11z',plus:'M8 3.3v9.4M3.3 8h9.4',more:'M4 8h.01M8 8h.01M12 8h.01',pencil:'M10.9 2.9l2.2 2.2L6 12.2H3.8V10L10.9 2.9z',copy:'M4.2 5.2h7.6v7.6H4.2zM6.8 3.2h7.6v7.6',trash:'M3.5 5h9M6 5V3.5h4V5m-5 0 .6 8h4.8l.6-8',chevron:'M5.5 3.8 9.7 8l-4.2 4.2',grip:'M5 4h.01M11 4h.01M5 8h.01M11 8h.01M5 12h.01M11 12h.01'}[kind];
  return <svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d={path} stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"/></svg>;
}
function stop(event:MouseEvent){event.stopPropagation()}
const staticTreeStrategy=()=>null;
const treeCollision:CollisionDetection=args=>{const hits=pointerWithin(args);const row=hits.find(hit=>/^(group|doc):/.test(String(hit.id)));return row?[row]:hits.length?hits:closestCenter(args)};

const branchStyle=(colorKey:BranchColorKey|null,extra:CSSProperties={})=>({...extra,...(colorKey?{'--branch':`var(--branch-${colorKey})`}:{})}) as CSSProperties;
function TreeGuides({depth,continuations,isLast}:{depth:number;continuations:boolean[];isLast:boolean}){if(depth===0)return null;return <span className="treeguides" aria-hidden="true">{continuations.map((show,level)=>show?<i className="treeguide vertical" style={{'--level':level} as CSSProperties} key={level}/>:null)}<i className={'treeguide elbow '+(isLast?'last':'continues')} style={{'--level':depth-1} as CSSProperties}/></span>}
function DropLine({id,depth,colorKey}:{id:string;depth:number;colorKey:BranchColorKey|null}){const drop=useDroppable({id});return <div ref={drop.setNodeRef} className={'treedropline '+(drop.isOver?'over':'')} style={branchStyle(colorKey,{'--depth':depth} as CSSProperties)}/>}
function RootDrop({count}:{count:number}){const drop=useDroppable({id:'drop:root'});return <div ref={drop.setNodeRef} className={'treeroot '+(drop.isOver?'over':'')}><span>未分组</span><span className="groupcount">{count}</span></div>}

function TreeActionMenu({anchor,title,onClose,onAddGroup,onRename,onCopy,onDelete}:{anchor:RefObject<HTMLButtonElement>;title:string;onClose:()=>void;onAddGroup:()=>void;onRename:()=>void;onCopy:()=>void;onDelete:()=>void}){
  const menu=useRef<HTMLDivElement>(null);const [position,setPosition]=useState<CSSProperties>({left:8,top:8,visibility:'hidden'});
  useLayoutEffect(()=>{
    const place=()=>{const trigger=anchor.current,popup=menu.current;if(!trigger||!popup)return;const triggerBox=trigger.getBoundingClientRect(),popupBox=popup.getBoundingClientRect(),edge=8,gap=6;const left=Math.min(Math.max(edge,triggerBox.right-popupBox.width),window.innerWidth-popupBox.width-edge);const below=triggerBox.bottom+gap,above=triggerBox.top-popupBox.height-gap;const top=below+popupBox.height<=window.innerHeight-edge?below:Math.max(edge,above);setPosition({left,top,visibility:'visible'})};
    const outside=(event:PointerEvent)=>{const target=event.target as Node;if(!menu.current?.contains(target)&&!anchor.current?.contains(target))onClose()};
    const escape=(event:KeyboardEvent)=>{if(event.key==='Escape'){event.preventDefault();onClose();anchor.current?.focus()}};
    place();const frame=requestAnimationFrame(()=>menu.current?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus());
    window.addEventListener('resize',place);document.addEventListener('scroll',place,true);document.addEventListener('pointerdown',outside,true);document.addEventListener('keydown',escape);
    return()=>{cancelAnimationFrame(frame);window.removeEventListener('resize',place);document.removeEventListener('scroll',place,true);document.removeEventListener('pointerdown',outside,true);document.removeEventListener('keydown',escape)};
  },[anchor,onClose]);
  return createPortal(<div ref={menu} className="treeactions" role="menu" aria-label={'分组操作 '+title} style={position} onClick={stop}><button role="menuitem" onClick={onAddGroup}><Icon kind="plus"/>新增子分组</button><button role="menuitem" onClick={onRename}><Icon kind="pencil"/>重命名</button><button role="menuitem" onClick={onCopy}><Icon kind="copy"/>复制整棵分组</button><button role="menuitem" className="danger" onClick={onDelete}><Icon kind="trash"/>删除整棵分组</button></div>,document.body);
}

function GroupRow({group,depth,count,colorKey,continuations,isLast,menuOpen,onMenu,onToggle,onAddDocument,onAddGroup,onRename,onCopy,onDelete}:{group:ProjectGroup;depth:number;count:number;colorKey:BranchColorKey|null;continuations:boolean[];isLast:boolean;menuOpen:boolean;onMenu:()=>void;onToggle:()=>void;onAddDocument:()=>void;onAddGroup:()=>void;onRename:()=>void;onCopy:()=>void;onDelete:()=>void}){
  const sortable=useSortable({id:itemId('group',group.id),data:{kind:'group',id:group.id}});const menuButton=useRef<HTMLButtonElement>(null);
  return <div ref={sortable.setNodeRef} className={'treerow treegroup '+(sortable.isDragging?'dragging ':'')+(sortable.isOver?'dropinside':'')} style={branchStyle(colorKey,{transform:CSS.Transform.toString(sortable.transform),transition:sortable.transition,'--depth':depth} as CSSProperties)} onClick={onToggle}>
    <TreeGuides depth={depth} continuations={continuations} isLast={isLast}/>
    <button className={'treechev '+(group.collapsed?'':'open')} aria-expanded={!group.collapsed} aria-label={(group.collapsed?'展开分组 ':'收起分组 ')+group.title} onClick={event=>{stop(event);onToggle()}}><Icon kind="chevron"/></button>
    <button className="treehandle" aria-label={'拖动分组 '+group.title} title="拖动分组" {...sortable.attributes} {...sortable.listeners} onClick={stop}><Icon kind="grip"/></button>
    <span className="treefolder"><Icon kind="folder"/></span><strong className="grow">{group.title}</strong><span className="groupcount">{count}</span>
    <button className="treequickadd" aria-label={'在分组中新建项目 '+group.title} title="在此分组中新建项目" onClick={event=>{stop(event);onAddDocument()}}><Icon kind="plus"/></button>
    <button ref={menuButton} className="treemore" aria-expanded={menuOpen} aria-haspopup="menu" aria-label={'分组更多操作 '+group.title} title="更多操作" onClick={event=>{stop(event);onMenu()}}><Icon kind="more"/></button>
    {menuOpen?<TreeActionMenu anchor={menuButton} title={group.title} onClose={onMenu} onAddGroup={onAddGroup} onRename={onRename} onCopy={onCopy} onDelete={onDelete}/>:null}
  </div>;
}

function DocumentRow({doc,depth,colorKey,continuations,isLast,active,onSelect}:{doc:Doc;depth:number;colorKey:BranchColorKey|null;continuations:boolean[];isLast:boolean;active:boolean;onSelect:()=>void}){
  const sortable=useSortable({id:itemId('doc',doc.id),data:{kind:'doc',id:doc.id}});const progress=doc.runtime.complete?'完成':(doc.rounds.findIndex(round=>round.id===doc.runtime.activeRoundId)+1)+'/'+doc.rounds.length;
  return <div ref={sortable.setNodeRef} className={'treerow treedoc '+(active?'active ':'')+(sortable.isDragging?'dragging':'')} aria-current={active?'true':undefined} style={branchStyle(colorKey,{transform:CSS.Transform.toString(sortable.transform),transition:sortable.transition,'--depth':depth} as CSSProperties)} onClick={onSelect}>
    <TreeGuides depth={depth} continuations={continuations} isLast={isLast}/><span className="treechevslot" aria-hidden="true"/><button className="treehandle" aria-label={'拖动项目 '+doc.title} title="拖动项目" {...sortable.attributes} {...sortable.listeners} onClick={stop}><Icon kind="grip"/></button><span className="treeprojecticon">{doc.icon}</span><span className="grow">{doc.title}</span><em className={'progresspill '+(doc.runtime.complete?'ok':'')}>{progress}</em>
  </div>;
}

export default function ProjectTree(props:Props){
  const {project}=props;const [active,setActive]=useState<TreeItemRef|null>(null);const [menuId,setMenuId]=useState<string|null>(null);
  const nodes=useMemo(()=>flattenProjectTree(project),[project]);const rootDocs=useMemo(()=>project.documents.filter(doc=>!project.projectGroups.some(group=>group.documentIds.includes(doc.id))),[project]);
  const counts=useMemo(()=>new Map(project.projectGroups.map(group=>{const ids=descendantGroupIds(project,group.id);return [group.id,new Set(project.projectGroups.filter(item=>ids.has(item.id)).flatMap(item=>item.documentIds)).size]})),[project]);
  const sensors=useSensors(useSensor(PointerSensor,{activationConstraint:{distance:5}}),useSensor(KeyboardSensor,{coordinateGetter:sortableKeyboardCoordinates}));
  const ids=nodes.map(node=>itemId(node.kind,node.id));const activeNode=active?nodes.find(node=>node.kind===active.kind&&node.id===active.id):undefined;const hasRootMarker=project.projectGroups.length>0;let rootInserted=false;
  return <DndContext sensors={sensors} collisionDetection={treeCollision} onDragStart={event=>setActive(decodeItem(String(event.active.id)))} onDragCancel={()=>setActive(null)} onDragEnd={event=>{const source=decodeItem(String(event.active.id)),target=event.over?decodeTarget(String(event.over.id)):null;setActive(null);if(source&&target)props.onMove(source,target)}}>
    <SortableContext items={ids} strategy={staticTreeStrategy}><div className="projecttree" onClick={()=>menuId&&setMenuId(null)}>
      {nodes.map(node=>{const rootMarker=hasRootMarker&&!rootInserted&&node.kind==='doc'&&node.parentGroupId===null?(rootInserted=true,<RootDrop key="root-drop" count={rootDocs.length}/>):null;return <div key={itemId(node.kind,node.id)}>{rootMarker}<DropLine id={beforeId(node.kind,node.id)} depth={node.depth} colorKey={node.branchColorKey}/>{node.kind==='group'&&node.group?<GroupRow group={node.group} depth={node.depth} colorKey={node.branchColorKey} continuations={node.guideContinuations} isLast={node.isLast} count={counts.get(node.id)||0} menuOpen={menuId===node.id} onMenu={()=>setMenuId(menuId===node.id?null:node.id)} onToggle={()=>props.onToggleGroup(node.id)} onAddDocument={()=>props.onAddDocument(node.id)} onAddGroup={()=>{setMenuId(null);props.onAddGroup(node.id)}} onRename={()=>{setMenuId(null);props.onRenameGroup(node.group!)}} onCopy={()=>{setMenuId(null);props.onCopyGroup(node.id)}} onDelete={()=>{setMenuId(null);props.onDeleteGroup(node.id)}}/>:node.doc?<DocumentRow doc={node.doc} depth={node.depth} colorKey={node.branchColorKey} continuations={node.guideContinuations} isLast={node.isLast} active={props.activeDocumentId===node.id} onSelect={()=>props.onSelectDocument(node.id)}/>:null}</div>})}
      {hasRootMarker&&!rootInserted?<RootDrop count={rootDocs.length}/>:null}
    </div></SortableContext>
    <DragOverlay>{active?<div className="treedragoverlay" style={branchStyle(activeNode?.branchColorKey||null)}>{active.kind==='group'?<span className="treefolder"><Icon kind="folder"/></span>:<span>{project.documents.find(doc=>doc.id===active.id)?.icon}</span>}<span>{active.kind==='group'?project.projectGroups.find(group=>group.id===active.id)?.title:project.documents.find(doc=>doc.id===active.id)?.title}</span></div>:null}</DragOverlay>
  </DndContext>;
}
