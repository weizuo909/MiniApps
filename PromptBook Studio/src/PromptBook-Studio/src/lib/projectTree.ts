import type {BranchColorKey,Doc,Project,ProjectGroup} from '../types';
import {cloneDocStructure,normalizeProject} from './workflow';
import {colorFromId,nextRootColor} from './presentation';

export type TreeItemRef={kind:'group'|'doc';id:string};
export type TreeDropTarget={mode:'inside'|'before';kind:'root'|'group'|'doc';id?:string};
export type FlatTreeNode={kind:'group'|'doc';id:string;parentGroupId:string|null;depth:number;rootGroupId:string|null;branchColorKey:BranchColorKey|null;guideContinuations:boolean[];isLast:boolean;group?:ProjectGroup;doc?:Doc};
export type GroupSubtreeStats={groupCount:number;documentCount:number;roundCount:number};

export function groupChildren(project:Project,parentGroupId:string|null):ProjectGroup[]{
  return project.projectGroups.filter(group=>group.parentGroupId===parentGroupId);
}

export function documentParent(project:Project,documentId:string):string|null{
  return project.projectGroups.find(group=>group.documentIds.includes(documentId))?.id||null;
}

export function descendantGroupIds(project:Project,rootId:string):Set<string>{
  const children=new Map<string,ProjectGroup[]>();
  for(const group of project.projectGroups){if(group.parentGroupId){const list=children.get(group.parentGroupId)||[];list.push(group);children.set(group.parentGroupId,list)}}
  const found=new Set<string>(),stack=[rootId];
  while(stack.length){const id=stack.pop()!;if(found.has(id))continue;found.add(id);for(const child of children.get(id)||[])stack.push(child.id)}
  return found;
}

export function orderedGroups(project:Project):Array<{group:ProjectGroup;depth:number}>{
  const out:Array<{group:ProjectGroup;depth:number}>=[],stack=groupChildren(project,null).slice().reverse().map(group=>({group,depth:0}));
  while(stack.length){const item=stack.pop()!;out.push(item);const children=groupChildren(project,item.group.id);for(let i=children.length-1;i>=0;i--)stack.push({group:children[i],depth:item.depth+1})}
  return out;
}

export function flattenProjectTree(project:Project):FlatTreeNode[]{
  const docs=new Map(project.documents.map(doc=>[doc.id,doc]));const out:FlatTreeNode[]=[];
  const visitContents=(parent:ProjectGroup,depth:number,root:ProjectGroup,guides:boolean[])=>{
    const items:Array<{kind:'group';group:ProjectGroup}|{kind:'doc';doc:Doc}>=[];
    for(const group of groupChildren(project,parent.id))items.push({kind:'group',group});
    for(const id of parent.documentIds){const doc=docs.get(id);if(doc)items.push({kind:'doc',doc})}
    items.forEach((item,index)=>{const isLast=index===items.length-1;if(item.kind==='group'){const group=item.group;out.push({kind:'group',id:group.id,parentGroupId:parent.id,depth,rootGroupId:root.id,branchColorKey:root.colorKey,guideContinuations:guides,isLast,group});if(!group.collapsed)visitContents(group,depth+1,root,[...guides,!isLast])}else out.push({kind:'doc',id:item.doc.id,parentGroupId:parent.id,depth,rootGroupId:root.id,branchColorKey:root.colorKey,guideContinuations:guides,isLast,doc:item.doc})});
  };
  const roots=groupChildren(project,null);
  roots.forEach((group,index)=>{out.push({kind:'group',id:group.id,parentGroupId:null,depth:0,rootGroupId:group.id,branchColorKey:group.colorKey,guideContinuations:[],isLast:index===roots.length-1,group});if(!group.collapsed)visitContents(group,1,group,[])});
  const rootDocs=project.documents.filter(doc=>documentParent(project,doc.id)===null);
  rootDocs.forEach((doc,index)=>out.push({kind:'doc',id:doc.id,parentGroupId:null,depth:0,rootGroupId:null,branchColorKey:null,guideContinuations:[],isLast:index===rootDocs.length-1,doc}));
  return out;
}

function moveDocumentInFlatOrder(project:Project,documentId:string,beforeId?:string){
  const index=project.documents.findIndex(doc=>doc.id===documentId);if(index<0)return;const [document]=project.documents.splice(index,1);
  const before=beforeId?project.documents.findIndex(doc=>doc.id===beforeId):-1;project.documents.splice(before<0?project.documents.length:before,0,document);
}

function placeGroup(project:Project,groupId:string,parentGroupId:string|null,beforeGroupId?:string){
  const index=project.projectGroups.findIndex(group=>group.id===groupId);if(index<0)return;const wasRoot=project.projectGroups[index].parentGroupId===null;const [group]=project.projectGroups.splice(index,1);group.parentGroupId=parentGroupId;
  if(!wasRoot&&parentGroupId===null)group.colorKey=nextRootColor(project);
  const before=beforeGroupId?project.projectGroups.findIndex(item=>item.id===beforeGroupId):-1;project.projectGroups.splice(before<0?project.projectGroups.length:before,0,group);
  if(parentGroupId){const parent=project.projectGroups.find(item=>item.id===parentGroupId);if(parent)parent.collapsed=false}
}

export function moveTreeItem(project:Project,active:TreeItemRef,target:TreeDropTarget):Project{
  if(target.kind===active.kind&&target.id===active.id)return project;
  const next=structuredClone(project);
  const targetGroup=target.kind==='group'&&target.id?next.projectGroups.find(group=>group.id===target.id):undefined;
  const targetDoc=target.kind==='doc'&&target.id?next.documents.find(doc=>doc.id===target.id):undefined;
  const targetDocParent=targetDoc?documentParent(next,targetDoc.id):null;
  if(active.kind==='group'){
    const group=next.projectGroups.find(item=>item.id===active.id);if(!group)return project;
    let parentGroupId:string|null=null,beforeGroupId:string|undefined;
    if(target.mode==='inside'&&targetGroup){parentGroupId=targetGroup.id}
    else if(target.kind==='group'&&targetGroup){parentGroupId=targetGroup.parentGroupId;beforeGroupId=targetGroup.id}
    else if(target.kind==='doc'&&targetDoc){parentGroupId=targetDocParent}
    const descendants=descendantGroupIds(next,group.id);
    if(parentGroupId&&descendants.has(parentGroupId))return project;
    placeGroup(next,group.id,parentGroupId,beforeGroupId);return normalizeProject(next);
  }
  const document=next.documents.find(item=>item.id===active.id);if(!document)return project;
  for(const group of next.projectGroups)group.documentIds=group.documentIds.filter(id=>id!==document.id);
  let parentGroupId:string|null=null,beforeDocumentId:string|undefined;
  if(target.mode==='inside'&&targetGroup)parentGroupId=targetGroup.id;
  else if(target.kind==='doc'&&targetDoc){parentGroupId=targetDocParent;beforeDocumentId=targetDoc.id}
  else if(target.kind==='group'&&targetGroup)parentGroupId=targetGroup.parentGroupId;
  if(parentGroupId){const parent=next.projectGroups.find(group=>group.id===parentGroupId);if(parent){const before=beforeDocumentId?parent.documentIds.indexOf(beforeDocumentId):-1;parent.documentIds.splice(before<0?parent.documentIds.length:before,0,document.id);parent.collapsed=false}}
  moveDocumentInFlatOrder(next,document.id,parentGroupId?undefined:beforeDocumentId);return normalizeProject(next);
}

export function moveDocumentToGroup(project:Project,documentId:string,targetGroupId:string|null):Project{
  return moveTreeItem(project,{kind:'doc',id:documentId},{mode:'inside',kind:targetGroupId?'group':'root',id:targetGroupId||undefined});
}

export function groupSubtreeStats(project:Project,groupId:string):GroupSubtreeStats{
  const groupIds=descendantGroupIds(project,groupId);const documentIds=new Set(project.projectGroups.filter(group=>groupIds.has(group.id)).flatMap(group=>group.documentIds));
  return {groupCount:groupIds.size,documentCount:documentIds.size,roundCount:project.documents.filter(doc=>documentIds.has(doc.id)).reduce((total,doc)=>total+doc.rounds.length,0)};
}

export function deleteProjectGroupSubtree(project:Project,groupId:string):Project{
  const groupIds=descendantGroupIds(project,groupId);const documentIds=new Set(project.projectGroups.filter(group=>groupIds.has(group.id)).flatMap(group=>group.documentIds));
  if(project.documents.length-documentIds.size<1)throw new Error('至少保留一个项目');
  return normalizeProject({...project,documents:project.documents.filter(doc=>!documentIds.has(doc.id)),projectGroups:project.projectGroups.filter(group=>!groupIds.has(group.id)),projectLinks:project.projectLinks.filter(([left,right])=>!documentIds.has(left)&&!documentIds.has(right))});
}

export function duplicateProjectGroupSubtree(project:Project,groupId:string):{project:Project;group:ProjectGroup;firstDocumentId:string|null}{
  const source=project.projectGroups.find(group=>group.id===groupId);if(!source)throw new Error('分组不存在');
  const groupIds=descendantGroupIds(project,groupId),groupMap=new Map<string,string>(),documentMap=new Map<string,string>(),copies:Doc[]=[];
  for(const group of project.projectGroups)if(groupIds.has(group.id))groupMap.set(group.id,crypto.randomUUID());
  for(const group of project.projectGroups)if(groupIds.has(group.id))for(const id of group.documentIds){const doc=project.documents.find(item=>item.id===id);if(!doc)continue;const copy=cloneDocStructure(doc,false);documentMap.set(id,copy.id);copies.push(copy)}
  const rootCopyIsRoot=source.parentGroupId===null;const rootColor=rootCopyIsRoot?nextRootColor(project):source.colorKey;
  const groups=project.projectGroups.filter(group=>groupIds.has(group.id)).map(group=>({...structuredClone(group),id:groupMap.get(group.id)!,title:group.id===groupId?group.title+' 副本':group.title,parentGroupId:group.id===groupId?group.parentGroupId:groupMap.get(group.parentGroupId||'')||null,colorKey:group.id===groupId?rootColor:colorFromId(groupMap.get(group.id)!),collapsed:false,documentIds:group.documentIds.map(id=>documentMap.get(id)).filter((id):id is string=>!!id)}));
  const root=groups.find(group=>group.id===groupMap.get(groupId))!;const sourceDocumentIds=new Set(documentMap.keys());
  const links=project.projectLinks.flatMap(([left,right])=>sourceDocumentIds.has(left)&&sourceDocumentIds.has(right)?[[documentMap.get(left)!,documentMap.get(right)!] as [string,string]]:[]);
  return {project:normalizeProject({...project,documents:[...project.documents,...copies],projectGroups:[...project.projectGroups,...groups],projectLinks:[...project.projectLinks,...links]}),group:root,firstDocumentId:copies[0]?.id||null};
}
