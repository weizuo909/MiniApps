import type {BackupInfo,ExportResult,ImportReport,OpenedProject,Project,ProjectPackage,RecentProject,SaveResult,StartupRecoveryInfo} from '../types';
export interface Backend{
  createProject(path:string,name:string,overwriteExisting:boolean):Promise<OpenedProject>;
  openProject(path:string):Promise<OpenedProject>;
  saveProject(path:string,expectedFingerprint:string,project:Project):Promise<SaveResult>;
  saveProjectAsNewVersion(path:string,project:Project):Promise<OpenedProject>;
  listBackups(path:string):Promise<BackupInfo[]>;
  restoreBackup(path:string,backupPath:string):Promise<OpenedProject>;
  importLegacyHtml(sourcePath:string,targetPath:string):Promise<ImportReport>;
  exportDeliveryHtml(path:string,project:Project):Promise<ExportResult>;
  getRecentProjects():Promise<RecentProject[]>;
  removeRecentProject(path:string):Promise<void>;
  startupRecoveryScan():Promise<StartupRecoveryInfo[]>;
  takePendingOpenPath():Promise<string|null>;
  closeProject():Promise<void>;
  writeProjectPackage(path:string,payload:ProjectPackage):Promise<void>;
  readProjectPackage(path:string):Promise<ProjectPackage>;
}
export function fp(s:string):string{let h=2166136261;for(let i=0;i<s.length;i++){h^=s.charCodeAt(i);h=Math.imul(h,16777619)}return (h>>>0).toString(16).padStart(8,'0')}
