from dataclasses import dataclass, field
from typing import Literal, Optional, List, Tuple
from disk_detector import DiskType


@dataclass
class SearchOptions:
    """搜索选项"""
    case_sensitive: bool = False  # 大小写敏感
    whole_word: bool = False  # 全字匹配
    use_regex: bool = False  # 使用正则表达式
    search_content: bool = False  # 搜索文件内容
    size_min: Optional[int] = None  # 最小文件大小（字节）
    size_max: Optional[int] = None  # 最大文件大小（字节）
    date_start: Optional[str] = None  # 开始日期 (YYYY-MM-DD)
    date_end: Optional[str] = None  # 结束日期 (YYYY-MM-DD)
    extensions: Optional[List[str]] = None  # 扩展名过滤
    exclude_patterns: Optional[List[str]] = None  # 排除模式
    max_results: Optional[int] = None  # 最大结果数
    lazy_load: bool = True  # 延迟加载详细信息
    use_scandir: bool = True  # 使用 scandir 替代 walk


@dataclass
class SearchConfig:
    """搜索配置"""
    disk_type: DiskType
    
    use_threading: bool = True
    use_multiprocessing: bool = False
    max_workers: int = 4
    
    enable_cache: bool = False
    cache_size: int = 1000
    
    batch_size: int = 100
    
    request_delay: float = 0.0
    
    enable_prefetch: bool = False
    prefetch_depth: int = 2
    
    search_options: SearchOptions = field(default_factory=SearchOptions)
    
    def get_description(self) -> str:
        """获取配置描述"""
        desc = []
        if self.use_multiprocessing:
            desc.append(f"多进程 ({self.max_workers}进程)")
        elif self.use_threading:
            desc.append(f"多线程 ({self.max_workers}线程)")
        else:
            desc.append("单线程")
        
        if self.enable_cache:
            desc.append(f"缓存({self.cache_size})")
        
        if self.enable_prefetch:
            desc.append(f"预读取({self.prefetch_depth}层)")
        
        if self.request_delay > 0:
            desc.append(f"延迟({self.request_delay}s)")
        
        if self.search_options.use_scandir:
            desc.append("scandir")
        
        if self.search_options.lazy_load:
            desc.append("延迟加载")
        
        return ", ".join(desc)


class SearchConfigFactory:
    """搜索配置工厂"""
    
    @staticmethod
    def get_config(disk_type: DiskType) -> SearchConfig:
        """根据硬盘类型获取最优配置"""
        
        configs = {
            'hdd': SearchConfig(
                disk_type='hdd',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=2,
                enable_cache=True,
                cache_size=500,
                batch_size=50,
                request_delay=0.0,
                enable_prefetch=False
            ),
            
            'ssd': SearchConfig(
                disk_type='ssd',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=8,
                enable_cache=False,
                cache_size=0,
                batch_size=200,
                request_delay=0.0,
                enable_prefetch=True,
                prefetch_depth=3
            ),
            
            'nvme': SearchConfig(
                disk_type='nvme',
                use_threading=True,
                use_multiprocessing=True,
                max_workers=16,
                enable_cache=False,
                cache_size=0,
                batch_size=500,
                request_delay=0.0,
                enable_prefetch=True,
                prefetch_depth=5
            ),
            
            'network': SearchConfig(
                disk_type='network',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=4,
                enable_cache=True,
                cache_size=1000,
                batch_size=20,
                request_delay=0.1,
                enable_prefetch=False
            ),
            
            'usb': SearchConfig(
                disk_type='usb',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=2,
                enable_cache=True,
                cache_size=300,
                batch_size=30,
                request_delay=0.05,
                enable_prefetch=False
            ),
            
            'unknown': SearchConfig(
                disk_type='unknown',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=4,
                enable_cache=False,
                cache_size=0,
                batch_size=100,
                request_delay=0.0,
                enable_prefetch=False
            ),
            
            'generic': SearchConfig(
                disk_type='generic',
                use_threading=True,
                use_multiprocessing=False,
                max_workers=4,
                enable_cache=False,
                cache_size=0,
                batch_size=100,
                request_delay=0.0,
                enable_prefetch=False
            )
        }
        
        return configs.get(disk_type, configs['generic'])
    
    @staticmethod
    def get_all_configs() -> dict:
        """获取所有配置"""
        return {
            'hdd': SearchConfigFactory.get_config('hdd'),
            'ssd': SearchConfigFactory.get_config('ssd'),
            'nvme': SearchConfigFactory.get_config('nvme'),
            'network': SearchConfigFactory.get_config('network'),
            'usb': SearchConfigFactory.get_config('usb'),
            'generic': SearchConfigFactory.get_config('generic')
        }
    
    @staticmethod
    def get_performance_estimate(disk_type: DiskType) -> dict:
        """获取性能预估"""
        estimates = {
            'hdd': {
                'speed': '慢',
                'improvement': '2-3倍',
                'description': '减少磁头移动，提升随机访问性能'
            },
            'ssd': {
                'speed': '快',
                'improvement': '3-5倍',
                'description': '充分利用 SSD 随机访问优势'
            },
            'nvme': {
                'speed': '极快',
                'improvement': '5-10倍',
                'description': '最大化 NVMe 高并发性能'
            },
            'network': {
                'speed': '受网络限制',
                'improvement': '2-4倍',
                'description': '减少网络请求，优化批次大小'
            },
            'usb': {
                'speed': '受接口限制',
                'improvement': '1.5-2倍',
                'description': '避免接口过载，使用缓存'
            },
            'generic': {
                'speed': '中等',
                'improvement': '基准',
                'description': '稳妥的默认配置，兼容性好'
            }
        }
        
        return estimates.get(disk_type, estimates['generic'])
