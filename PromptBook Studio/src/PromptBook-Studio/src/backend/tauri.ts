import {invoke,isTauri} from '@tauri-apps/api/core';
import type {Backend} from './adapter';
import type {BackupInfo,ExportResult,ImportReport,OpenedProject,Project,ProjectPackage,RecentProject,SaveResult,StartupRecoveryInfo} from '../types';
export const tauriBackend:Backend={
  createProject:(path,name,overwriteExisting)=>invoke<OpenedProject>('create_project',{path,name,overwriteExisting}),
  openProject:(path)=>invoke<OpenedProject>('open_project',{path}),
  saveProject:(path,expectedFingerprint,project:Project)=>invoke<SaveResult>('save_project',{path,expectedFingerprint,project}),
  saveProjectAsNewVersion:(path,project)=>invoke<OpenedProject>('save_project_as_new_version',{path,project}),
  listBackups:(path)=>invoke<BackupInfo[]>('list_backups',{path}),
  restoreBackup:(path,backupPath)=>invoke<OpenedProject>('restore_backup',{path,backupPath}),
  importLegacyHtml:(sourcePath,targetPath)=>invoke<ImportReport>('import_legacy_html',{sourcePath,targetPath}),
  exportDeliveryHtml:(path,project)=>invoke<ExportResult>('export_delivery_html',{path,project}),
  getRecentProjects:()=>invoke<RecentProject[]>('get_recent_projects'),
  removeRecentProject:(path)=>invoke<void>('remove_recent_project',{path}),
  startupRecoveryScan:()=>invoke<StartupRecoveryInfo[]>('startup_recovery_scan'),
  takePendingOpenPath:()=>invoke<string|null>('take_pending_open_path'),
  closeProject:()=>invoke<void>('close_project'),
  writeProjectPackage:(path,payload:ProjectPackage)=>invoke<void>('write_project_package',{path,payload}),
  readProjectPackage:(path)=>invoke<ProjectPackage>('read_project_package',{path})
};
export const hasTauri=(()=>{try{return isTauri()}catch{return false}})();
