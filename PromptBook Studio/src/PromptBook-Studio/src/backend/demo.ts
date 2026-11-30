import {fp,Backend} from './adapter';
import {BackupInfo,ImportReport,OpenedProject,Project,ProjectPackage,RecentProject,SaveResult,StartupRecoveryInfo,TiptapNode,emptyProject,emptyRuntime} from '../types';
const store=new Map<string,OpenedProject>();const backupStore=new Map<string,{info:BackupInfo;project:Project}[]>();const recents:RecentProject[]=[];const packages=new Map<string,ProjectPackage>();
function clone<T>(v:T):T{return JSON.parse(JSON.stringify(v)) as T}
function opened(path:string,project:Project,warnings:string[]=[]):OpenedProject{return {path,fingerprint:fp(JSON.stringify(project)),project,warnings}}
function touchRecent(path:string,name:string){const i=recents.findIndex(r=>r.path===path);if(i>=0)recents.splice(i,1);recents.unshift({path,name,lastOpenedAt:new Date().toISOString(),exists:true})}
function sampleContent(topic:string,round:string):TiptapNode{return {type:'doc',content:[
  {type:'heading',attrs:{level:2},content:[{type:'text',text:topic+' · '+round}]},
  {type:'paragraph',content:[{type:'text',text:'客户：{{客户名称}}；问题：{{问题描述}}。请输出结论、依据与待确认事项。'}]},
  {type:'bulletList',content:[{type:'listItem',content:[{type:'paragraph',content:[{type:'text',text:'停止输入约 1 秒后自动保存，结构操作立即保存。'}]}]}]},
  {type:'codeBlock',content:[{type:'text',text:'输出格式：结论 → 依据 → 待确认事项'}]}
]}}
function seedProject(name:string):Project{
  const p=emptyProject(name);const topics=['涉税鉴证','一般税务咨询','专业税务顾问'];const rounds=[['鉴证计划','证据清单','结论复核'],['问题澄清','政策匹配','答复草稿'],['风险画像','方案比较','落地清单']];
  const icons=['🧾','💬','🧭'];p.documents=topics.map((t,i)=>{const rs=rounds[i].map(r=>({id:crypto.randomUUID(),title:r,content:sampleContent(t,r)}));const vars=[{id:crypto.randomUUID(),name:'客户名称',origin:'auto' as const},{id:crypto.randomUUID(),name:'问题描述',origin:'auto' as const}];return {id:crypto.randomUUID(),title:t,icon:icons[i],rounds:rs,variables:vars,runtime:emptyRuntime(rs[0].id)}});
  return p;
}
export const demoBackend:Backend={
  async createProject(path,name,overwriteExisting){const current=store.get(path);if(current&&!overwriteExisting)throw new Error('目标工程文件已存在，且未确认覆盖');if(current){const arr=backupStore.get(path)||[];const ts=Date.now();const backupPath=path+'.bak-'+ts;arr.unshift({info:{path:backupPath,fileName:(path.split(/[\\/]/).pop()||'project')+'.bak-'+ts,createdAt:new Date().toISOString(),size:JSON.stringify(current.project).length},project:clone(current.project)});backupStore.set(path,arr.slice(0,3))}else backupStore.set(path,[]);const o=opened(path,seedProject(name));store.set(path,o);touchRecent(path,name);return clone(o)},
  async openProject(path){let o=store.get(path);if(!o){const base=path.split(/[\\/]/).pop()?.replace(/\.promptbook$/i,'')||'示例工程';o=opened(path,seedProject(base),['演示环境未找到原文件，已载入示例内容']);store.set(path,o)}touchRecent(path,o.project.metadata.name);return clone(o)},
  async saveProject(path,expectedFingerprint,project):Promise<SaveResult>{const cur=store.get(path);if(!cur||cur.fingerprint!==expectedFingerprint)throw new Error('conflict: 磁盘指纹已变化（检测到外部修改），请重新载入或另存新版本');const arr=backupStore.get(path)||[];const ts=Date.now();const backupPath=path+'.bak-'+ts;arr.unshift({info:{path:backupPath,fileName:(path.split(/[\\/]/).pop()||'project')+'.bak-'+ts,createdAt:new Date().toISOString(),size:JSON.stringify(cur.project).length},project:clone(cur.project)});backupStore.set(path,arr.slice(0,3));project.metadata.revision+=1;project.metadata.updatedAt=new Date().toISOString();const o=opened(path,project);store.set(path,o);return {path,fingerprint:o.fingerprint,revision:project.metadata.revision,savedAt:project.metadata.updatedAt,backupCreated:backupPath}},
  async saveProjectAsNewVersion(path,project){project.projectId=crypto.randomUUID();project.metadata.revision=0;project.metadata.updatedAt=new Date().toISOString();const o=opened(path,project);store.set(path,o);backupStore.set(path,[]);touchRecent(path,project.metadata.name);return clone(o)},
  async listBackups(path){return (backupStore.get(path)||[]).map(b=>clone(b.info))},
  async restoreBackup(path,backupPath){const hit=(backupStore.get(path)||[]).find(b=>b.info.path===backupPath);if(!hit)throw new Error('备份不存在：'+backupPath);const o=opened(path,clone(hit.project),['已从备份恢复，请核对内容后再继续编辑']);store.set(path,o);return clone(o)},
  async importLegacyHtml(sourcePath,targetPath):Promise<ImportReport>{const p=seedProject('导入旧版工程');const o=opened(targetPath,p,['旧版概览标题未重复写入轮次正文']);store.set(targetPath,o);backupStore.set(targetPath,[]);touchRecent(targetPath,p.metadata.name);return {sourcePath,targetPath,opened:clone(o),documentCount:p.documents.length,roundCount:p.documents.reduce((n,d)=>n+d.rounds.length,0),filteredItems:['<script','javascript:','onclick='],warnings:['已按允许清单过滤潜在危险标记'],contentSha256:fp(sourcePath)}},
  async exportDeliveryHtml(path,project){return {path,deliveryId:crypto.randomUUID(),contentSha256:fp(JSON.stringify(project)),exportedAt:new Date().toISOString()}},
  async getRecentProjects(){return clone(recents.slice(0,10))},
  async removeRecentProject(path){const i=recents.findIndex(r=>r.path===path);if(i>=0)recents.splice(i,1)},
  async startupRecoveryScan():Promise<StartupRecoveryInfo[]>{return []},
  async takePendingOpenPath():Promise<string|null>{return null},
  async closeProject(){},
  async writeProjectPackage(path,payload){packages.set(path,clone(payload))},
  async readProjectPackage(path){const hit=packages.get(path);if(hit)return clone(hit);const cur=store.get(path);if(cur){return {format:'promptbook-projects',version:2,exportedAt:new Date().toISOString(),projects:cur.project.documents.map(d=>({id:d.id,title:d.title,icon:d.icon,rounds:d.rounds,variables:d.variables})),links:cur.project.projectLinks,includeRuntime:false}}throw new Error('项目包不存在：'+path)}
};
