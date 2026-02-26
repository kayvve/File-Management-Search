import os
import sys
import subprocess
import json
from typing import Literal, Optional, Dict
from pathlib import Path

DiskType = Literal['hdd', 'ssd', 'nvme', 'network', 'usb', 'unknown', 'generic']


class DiskTypeDetector:
    """硬盘类型检测器 - 使用 PowerShell 方法"""
    
    def __init__(self):
        self.cache: Dict[str, DiskType] = {}
        self.config_file = Path(__file__).parent / 'disk_config.json'
        self.config = self._load_config()
    
    def _load_config(self) -> Dict:
        """加载配置文件"""
        try:
            if self.config_file.exists():
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return {}
    
    def _save_config(self):
        """保存配置文件"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass
    
    def get_disk_type(self, path: str, use_cache: bool = True) -> DiskType:
        """获取指定路径的硬盘类型"""
        if not os.path.exists(path):
            return 'unknown'
        
        path = os.path.abspath(path)
        
        if use_cache and path in self.cache:
            return self.cache[path]
        
        disk_type = self._detect_disk_type(path)
        
        if use_cache:
            self.cache[path] = disk_type
        
        return disk_type
    
    def _detect_disk_type(self, path: str) -> DiskType:
        """检测硬盘类型"""
        if sys.platform != 'win32':
            return 'generic'
        
        try:
            drive = os.path.splitdrive(path)[0]
            
            if not drive:
                return 'generic'
            
            if self._is_network_drive(drive):
                return 'network'
            
            if self._is_removable_drive(drive):
                return 'usb'
            
            return self._detect_disk_type_powershell(drive)
            
        except Exception:
            return 'generic'
    
    def _is_network_drive(self, drive: str) -> bool:
        """检查是否为网络驱动器"""
        try:
            import ctypes
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive)
            return drive_type == 4
        except Exception:
            return False
    
    def _is_removable_drive(self, drive: str) -> bool:
        """检查是否为可移动驱动器"""
        try:
            import ctypes
            drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive)
            return drive_type == 2
        except Exception:
            return False
    
    def _detect_disk_type_powershell(self, drive: str) -> DiskType:
        """使用 PowerShell 检测硬盘类型"""
        try:
            drive_letter = drive.rstrip('\\')
            
            # 使用 WMI 查询获取驱动器对应的物理磁盘信息
            cmd = f'''powershell "Get-CimInstance Win32_LogicalDisk | Where-Object {{ $_.DeviceID -eq '{drive_letter}\' }} | ForEach-Object {{ $disk = Get-CimInstance Win32_DiskPartition -Filter \"DeviceID='$($_.DeviceID.replace(':',''))'\" | Select-Object -First 1; if ($disk) {{ Get-PhysicalDisk -DeviceId $disk.DiskIndex | Select-Object DeviceId, MediaType, BusType }} }} | ConvertTo-Json"'''
            
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                shell=True,
                timeout=10,
                encoding='utf-8',
                errors='ignore'
            )
            
            if result.returncode == 0 and result.stdout:
                try:
                    disk_info = json.loads(result.stdout)
                    
                    if disk_info:
                        media_type = disk_info.get('MediaType', '').upper()
                        bus_type = disk_info.get('BusType', '').upper()
                        
                        if 'NVME' in bus_type:
                            return 'nvme'
                        elif 'SSD' in media_type:
                            return 'ssd'
                        elif 'HDD' in media_type:
                            return 'hdd'
                        elif bus_type == 'SATA' and media_type == 'SSD':
                            return 'ssd'
                        elif bus_type == 'SATA' and media_type == 'HDD':
                            return 'hdd'
                except json.JSONDecodeError:
                    pass
            
            return 'generic'
            
        except subprocess.TimeoutExpired:
            return 'generic'
        except Exception:
            return 'generic'
    
    def clear_cache(self):
        """清除缓存"""
        self.cache.clear()
    
    def set_manual_disk_type(self, path: str, disk_type: DiskType):
        """手动设置硬盘类型"""
        path = os.path.abspath(path)
        self.cache[path] = disk_type
        self.config['manual_disk_types'] = self.config.get('manual_disk_types', {})
        self.config['manual_disk_types'][path] = disk_type
        self._save_config()
    
    def get_manual_disk_type(self, path: str) -> Optional[DiskType]:
        """获取手动设置的硬盘类型"""
        path = os.path.abspath(path)
        manual_types = self.config.get('manual_disk_types', {})
        return manual_types.get(path)
    
    def get_disk_type_info(self, disk_type: DiskType) -> Dict:
        """获取硬盘类型信息"""
        info = {
            'hdd': {
                'name': '机械硬盘 (HDD)',
                'description': '传统机械硬盘，随机访问性能较差',
                'icon': '💾',
                'speed': '慢',
                'recommendation': '单线程顺序访问'
            },
            'ssd': {
                'name': '固态硬盘 (SSD)',
                'description': '固态硬盘，随机访问性能好',
                'icon': '⚡',
                'speed': '快',
                'recommendation': '多线程搜索'
            },
            'nvme': {
                'name': 'NVMe 固态硬盘',
                'description': '高性能 NVMe 固态硬盘',
                'icon': '🚀',
                'speed': '极快',
                'recommendation': '多进程高并发'
            },
            'network': {
                'name': '网络驱动器',
                'description': '网络存储设备',
                'icon': '🌐',
                'speed': '受网络限制',
                'recommendation': '小批次延迟控制'
            },
            'usb': {
                'name': 'USB 驱动器',
                'description': 'USB 外接存储设备',
                'icon': '🔌',
                'speed': '受接口限制',
                'recommendation': '低并发缓存'
            },
            'unknown': {
                'name': '未知类型',
                'description': '无法识别的硬盘类型',
                'icon': '❓',
                'speed': '未知',
                'recommendation': '使用通用模式'
            },
            'generic': {
                'name': '通用模式',
                'description': '稳妥的默认配置',
                'icon': '🛡️',
                'speed': '中等',
                'recommendation': '4线程，兼容性好'
            }
        }
        
        return info.get(disk_type, info['generic'])
