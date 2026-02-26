import sys
import os
import shutil
import subprocess
import time
import threading
import re
import json
import logging
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor, as_completed
from typing import Optional, List, Dict, Callable
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, 
                             QPushButton, QLabel, QLineEdit, QTableWidget, QTableWidgetItem, 
                             QHeaderView, QFileDialog, QGroupBox, QMenu, QAction, QMessageBox, 
                             QCheckBox, QProgressBar, QScrollArea, QTextEdit, QSplitter, 
                             QRadioButton, QButtonGroup, QComboBox, QDateEdit, QSpinBox, QTabWidget)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QDate
from PyQt5.QtGui import QPixmap, QIcon

# Windows API for modifying title bar color
try:
    import ctypes
    from ctypes import wintypes
    
    # Load user32.dll
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    
    # Define constants
    DWMWINDOWATTRIBUTE = ctypes.c_int
    DWMWA_COLORIZATION_COLOR = 2
    DWMWA_COLORIZATION_COLOR_BALANCE = 11
    DWMWA_COLORIZATION_TRANSITION_ON_MAXIMIZED = 3
    DWMWA_USE_IMMERSIVE_DARK_MODE = 20
    
    # Define functions
    user32.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        DWMWINDOWATTRIBUTE,
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_uint
    ]
    user32.DwmSetWindowAttribute.restype = wintypes.BOOL
    
    def set_dark_title_bar(hwnd):
        """Set dark title bar for Windows 10+"""
        try:
            # Enable dark mode for title bar
            dark_mode = ctypes.c_bool(True)
            user32.DwmSetWindowAttribute(
                hwnd,
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                ctypes.byref(dark_mode),
                ctypes.sizeof(dark_mode)
            )
            return True
        except Exception:
            return False
            
except Exception:
    # If Windows API is not available, do nothing
    def set_dark_title_bar(hwnd):
        return False

from disk_detector import DiskTypeDetector
from search_config import SearchConfigFactory, SearchConfig, SearchOptions
from file_indexer import FileIndexer, FileIndexEntry
from search_history import SearchHistory

# 配置日志系统
from logging.handlers import RotatingFileHandler

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        RotatingFileHandler('app.log', maxBytes=10*1024*1024, backupCount=5, encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class SearchThread(QThread):
    searchFinished = pyqtSignal(list)
    searchProgress = pyqtSignal(int, str)
    indexProgress = pyqtSignal(str)

    def __init__(self, search_path, keyword, file_types=None, search_config=None,
                 use_index: bool = False):
        super().__init__()
        self.search_path = search_path
        self.keyword = keyword
        self.file_types = file_types
        self.search_config = search_config or SearchConfigFactory.get_config('generic')
        self.use_index = use_index
        self.is_running = True
        
        # 文件类型映射
        self.type_map = {
            '.dwg': 'dwg',
            '.doc': '文档类', '.docx': '文档类', '.xls': '文档类', '.xlsx': '文档类', 
            '.txt': '文档类', '.csv': '文档类', '.rtf': '文档类',
            '.pdf': 'pdf',
            '.ppt': 'ppt', '.pptx': 'ppt',
            '.jpg': '图像类', '.jpeg': '图像类', '.png': '图像类', '.gif': '图像类', 
            '.bmp': '图像类', '.ico': '图像类', '.tiff': '图像类', '.webp': '图像类',
            '.mp3': '声音类', '.wav': '声音类', '.wma': '声音类', '.flac': '声音类', 
            '.aac': '声音类', '.ogg': '声音类',
            '.mp4': '影像类', '.avi': '影像类', '.mkv': '影像类', '.mov': '影像类', 
            '.wmv': '影像类', '.flv': '影像类', '.rmvb': '影像类',
            '.skp': 'skp',
            '.bak': 'bak',
            '.zip': '压缩包', '.rar': '压缩包', '.7z': '压缩包', '.tar': '压缩包', 
            '.gz': '压缩包', '.bz2': '压缩包',
            '.exe': '安装文件', '.msi': '安装文件', '.app': '安装文件', '.dmg': '安装文件',
            '.py': '代码文件', '.js': '代码文件', '.html': '代码文件', '.css': '代码文件',
            '.java': '代码文件', '.cpp': '代码文件', '.c': '代码文件', '.h': '代码文件'
        }
        self.file_types_set = set(file_types) if file_types else None
        self.file_cache = {}
        
        # 文本扩展名（用于内容搜索）
        self.text_extensions = {'.txt', '.py', '.js', '.html', '.css', '.json', '.xml', 
                               '.md', '.csv', '.log', '.ini', '.cfg', '.conf', '.yaml', 
                               '.yml', '.toml', '.rst', '.sql', '.sh', '.bat', '.cmd'}
        
        # 索引器
        self.indexer = FileIndexer() if use_index else None

    def run(self):
        """运行搜索"""
        if self.use_index and self.indexer:
            self._run_with_index()
        elif self.search_config.use_multiprocessing:
            self._run_multiprocess()
        elif self.search_config.use_threading:
            self._run_threaded()
        else:
            self._run_single()

    def _run_single(self):
        """单线程搜索（使用 scandir）"""
        results = []
        count = 0
        
        if not os.path.exists(self.search_path):
            self.searchFinished.emit([])
            return

        try:
            if self.search_config.search_options.use_scandir:
                # 使用 scandir 遍历（性能更好）
                for entry in self._scandir_recursive(self.search_path):
                    if not self.is_running:
                        break
                    
                    if self._match_file(entry.name):
                        file_path = entry.path
                        if self._match_all_filters(entry):
                            file_info = self._get_file_info(file_path, entry.name, entry)
                            if file_info:
                                results.append(file_info)
                                count += 1
                                if count % 100 == 0:
                                    self.searchProgress.emit(count, file_path)
                                
                                # 检查最大结果限制
                                if self.search_config.search_options.max_results:
                                    if count >= self.search_config.search_options.max_results:
                                        break
            else:
                # 使用传统的 os.walk
                for root, dirs, files in os.walk(self.search_path):
                    if not self.is_running:
                        break
                    
                    dirs[:] = [d for d in dirs if not d.startswith('.')]
                        
                    for file in files:
                        if not self.is_running:
                            break
                        
                        if self._match_file(file):
                            file_path = os.path.join(root, file)
                            if self._match_all_filters_path(file_path, file):
                                file_info = self._get_file_info(file_path, file)
                                if file_info:
                                    results.append(file_info)
                                    count += 1
                                    if count % 100 == 0:
                                        self.searchProgress.emit(count, file_path)
                                    
                                    if self.search_config.search_options.max_results:
                                        if count >= self.search_config.search_options.max_results:
                                            break
                                
        except Exception as e:
            logger.error(f"搜索错误: {e}")
            
        self.searchFinished.emit(results)

    def _run_threaded(self):
        """多线程搜索（流式处理）"""
        results = []
        lock = threading.Lock()
        count = 0
        
        if not os.path.exists(self.search_path):
            self.searchFinished.emit([])
            return

        try:
            batch = []
            batch_size = self.search_config.batch_size
            
            if self.search_config.search_options.use_scandir:
                # 使用 scandir + 流式批处理
                for entry in self._scandir_recursive(self.search_path):
                    if not self.is_running:
                        break
                    
                    if self._match_file(entry.name):
                        file_path = entry.path
                        if self._match_all_filters(entry):
                            batch.append((file_path, entry.name, entry))
                            
                            if len(batch) >= batch_size:
                                processed = self._process_batch(batch, results, lock)
                                count += processed
                                self.searchProgress.emit(count, file_path)
                                batch = []
                                
                                if self.search_config.search_options.max_results:
                                    if count >= self.search_config.search_options.max_results:
                                        break
                
                # 处理剩余的批次
                if batch and self.is_running:
                    processed = self._process_batch(batch, results, lock)
                    count += processed
                    self.searchProgress.emit(count, batch[-1][0] if batch else '')
            else:
                # 使用 os.walk + 流式批处理
                for root, dirs, files in os.walk(self.search_path):
                    if not self.is_running:
                        break
                    
                    dirs[:] = [d for d in dirs if not d.startswith('.')]
                    
                    for file in files:
                        if not self.is_running:
                            break
                        
                        if self._match_file(file):
                            file_path = os.path.join(root, file)
                            if self._match_all_filters_path(file_path, file):
                                batch.append((file_path, file, None))
                                
                                if len(batch) >= batch_size:
                                    processed = self._process_batch(batch, results, lock)
                                    count += processed
                                    self.searchProgress.emit(count, file_path)
                                    batch = []
                                    
                                    if self.search_config.search_options.max_results:
                                        if count >= self.search_config.search_options.max_results:
                                            break
                
                # 处理剩余的批次
                if batch and self.is_running:
                    processed = self._process_batch(batch, results, lock)
                    count += processed
                    self.searchProgress.emit(count, batch[-1][0] if batch else '')
                        
        except Exception as e:
            logger.error(f"搜索错误: {e}")
            
        self.searchFinished.emit(results)
    
    def _run_multiprocess(self):
        """多进程搜索（仅用于 NVMe）"""
        results = []
        
        if not os.path.exists(self.search_path):
            self.searchFinished.emit([])
            return

        try:
            # 收集所有匹配的文件路径
            matched_files = []
            
            for entry in self._scandir_recursive(self.search_path):
                if not self.is_running:
                    break
                
                if self._match_file(entry.name):
                    if self._match_all_filters(entry):
                        matched_files.append((entry.path, entry.name))
                        
                        if self.search_config.search_options.max_results:
                            if len(matched_files) >= self.search_config.search_options.max_results:
                                break
            
            # 使用多进程处理文件信息
            with ProcessPoolExecutor(max_workers=self.search_config.max_workers) as executor:
                futures = []
                
                for file_path, file_name in matched_files:
                    if not self.is_running:
                        break
                    
                    if self.search_config.request_delay > 0:
                        time.sleep(self.search_config.request_delay)
                    
                    # 传递必要的参数给进程
                    future = executor.submit(
                        self._get_file_info_process,
                        file_path, file_name
                    )
                    futures.append((future, file_path))
                
                for i, (future, file_path) in enumerate(futures):
                    if not self.is_running:
                        break
                    
                    try:
                        file_info = future.result(timeout=10)
                        if file_info:
                            results.append(file_info)
                    except Exception as e:
                        logger.warning(f"处理文件错误 {file_path}: {e}")
                    
                    if i % 100 == 0:
                        self.searchProgress.emit(i, file_path)
                        
        except Exception as e:
            logger.error(f"多进程搜索错误: {e}")
            
        self.searchFinished.emit(results)
    
    def _run_with_index(self):
        """使用索引搜索"""
        if not self.indexer:
            self._run_single()
            return
        
        try:
            options = self.search_config.search_options
            
            # 从索引中搜索
            results = self.indexer.advanced_search(
                keyword=self.keyword,
                case_sensitive=options.case_sensitive,
                whole_word=options.whole_word,
                use_regex=options.use_regex,
                min_size=options.size_min,
                max_size=options.size_max,
                date_start=options.date_start,
                date_end=options.date_end,
                extensions=options.extensions,
                file_types=list(self.file_types_set) if self.file_types_set else None,
                limit=options.max_results
            )
            
            # 转换为文件信息格式
            formatted_results = []
            for i, item in enumerate(results):
                file_info = {
                    'name': item['name'],
                    'path': item['path'],
                    'size': self.format_size(item['size']),
                    'date': datetime.fromtimestamp(item['mtime']).strftime('%Y-%m-%d %H:%M:%S'),
                    'type': item['file_type'],
                    'ext': item['ext']
                }
                
                # 内容搜索（如果启用）
                if options.search_content:
                    file_ext = os.path.splitext(item['name'])[1].lower()
                    if file_ext in self.text_extensions:
                        if self._search_content(item['path'], self.keyword, options):
                            formatted_results.append(file_info)
                            self.searchProgress.emit(len(formatted_results), item['path'])
                        elif i % 100 == 0:
                            self.searchProgress.emit(i, item['path'])
                    else:
                        formatted_results.append(file_info)
                else:
                    formatted_results.append(file_info)
                
                if len(formatted_results) % 100 == 0:
                    self.searchProgress.emit(len(formatted_results), item['path'])
            
            self.searchFinished.emit(formatted_results)
            
        except Exception as e:
            logger.error(f"索引搜索错误: {e}")
            # 降级到普通搜索
            self._run_single()

    def _get_file_info(self, file_path, file_name, entry=None):
        """获取文件信息（支持延迟加载）"""
        try:
            if self.search_config.enable_cache and file_path in self.file_cache:
                return self.file_cache[file_path]
            
            # 使用 entry 的 stat 信息（更快）
            if entry:
                stat = entry.stat()
            else:
                stat = os.stat(file_path)
            
            file_size = stat.st_size
            file_date = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            file_ext = os.path.splitext(file_name)[1].lower()
            file_type = self.type_map.get(file_ext, '其它类')
            
            if self.file_types_set is None or file_type in self.file_types_set:
                file_info = {
                    'name': file_name,
                    'path': file_path,
                    'size': self.format_size(file_size),
                    'date': file_date,
                    'type': file_type,
                    'ext': file_ext
                }
                
                if self.search_config.enable_cache:
                    if len(self.file_cache) >= self.search_config.cache_size:
                        self.file_cache.pop(next(iter(self.file_cache)))
                    self.file_cache[file_path] = file_info
                
                return file_info
            
            return None
            
        except (PermissionError, OSError):
            return None
    
    @staticmethod
    def _get_file_info_process(file_path, file_name):
        """多进程版本的文件信息获取"""
        try:
            stat = os.stat(file_path)
            
            file_size = stat.st_size
            file_date = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
            file_ext = os.path.splitext(file_name)[1].lower()
            
            return {
                'name': file_name,
                'path': file_path,
                'size': file_size,
                'size_formatted': SearchThread._format_size_static(file_size),
                'date': file_date,
                'ext': file_ext
            }
        except (PermissionError, OSError):
            return None
    
    @staticmethod
    def _format_size_static(size):
        """静态方法：格式化文件大小"""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.2f} {unit}"
            size /= 1024
        return f"{size:.2f} TB"

    def get_file_type(self, ext):
        return self.type_map.get(ext, '其它类')

    def format_size(self, size):
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size < 1024:
                return f"{size:.2f} {unit}"
            size /= 1024
        return f"{size:.2f} TB"

    def stop(self):
        self.is_running = False
        self.wait()
    
    def _scandir_recursive(self, path):
        """递归使用 scandir 遍历目录（生成器）"""
        try:
            with os.scandir(path) as it:
                for entry in it:
                    if not self.is_running:
                        return
                    
                    if entry.is_dir(follow_symlinks=False):
                        # 跳过隐藏目录
                        if not entry.name.startswith('.'):
                            yield from self._scandir_recursive(entry.path)
                    else:
                        yield entry
        except (PermissionError, OSError):
            pass
    
    def _match_file(self, filename):
        """匹配文件名"""
        options = self.search_config.search_options
        search_keyword = self.keyword if options.case_sensitive else self.keyword.lower()
        compare_name = filename if options.case_sensitive else filename.lower()
        
        if options.use_regex:
            try:
                pattern = re.compile(search_keyword, re.IGNORECASE if not options.case_sensitive else 0)
                return pattern.search(filename) is not None
            except re.error:
                return False
        
        if options.whole_word:
            return search_keyword == compare_name
        else:
            return search_keyword in compare_name
    
    def _match_all_filters(self, entry):
        """匹配所有过滤条件（使用 entry）"""
        try:
            stat = entry.stat()
            
            # 大小过滤
            options = self.search_config.search_options
            if options.size_min is not None and stat.st_size < options.size_min:
                return False
            if options.size_max is not None and stat.st_size > options.size_max:
                return False
            
            # 日期过滤
            if options.date_start:
                try:
                    start_ts = datetime.strptime(options.date_start, '%Y-%m-%d').timestamp()
                    if stat.st_mtime < start_ts:
                        return False
                except ValueError:
                    pass
            
            if options.date_end:
                try:
                    end_ts = datetime.strptime(options.date_end, '%Y-%m-%d').timestamp()
                    if stat.st_mtime > end_ts:
                        return False
                except ValueError:
                    pass
            
            # 扩展名过滤
            if options.extensions:
                ext = os.path.splitext(entry.name)[1].lower()
                if ext not in [e.lower() for e in options.extensions]:
                    return False
            
            # 排除模式
            if options.exclude_patterns:
                for pattern in options.exclude_patterns:
                    if pattern in entry.name:
                        return False
            
            return True
            
        except (PermissionError, OSError):
            return False
    
    def _match_all_filters_path(self, file_path, filename):
        """匹配所有过滤条件（使用路径）"""
        try:
            stat = os.stat(file_path)
            
            options = self.search_config.search_options
            
            # 大小过滤
            if options.size_min is not None and stat.st_size < options.size_min:
                return False
            if options.size_max is not None and stat.st_size > options.size_max:
                return False
            
            # 日期过滤
            if options.date_start:
                try:
                    start_ts = datetime.strptime(options.date_start, '%Y-%m-%d').timestamp()
                    if stat.st_mtime < start_ts:
                        return False
                except ValueError:
                    pass
            
            if options.date_end:
                try:
                    end_ts = datetime.strptime(options.date_end, '%Y-%m-%d').timestamp()
                    if stat.st_mtime > end_ts:
                        return False
                except ValueError:
                    pass
            
            # 扩展名过滤
            if options.extensions:
                ext = os.path.splitext(filename)[1].lower()
                if ext not in [e.lower() for e in options.extensions]:
                    return False
            
            # 排除模式
            if options.exclude_patterns:
                for pattern in options.exclude_patterns:
                    if pattern in filename:
                        return False
            
            return True
            
        except (PermissionError, OSError):
            return False
    
    def _process_batch(self, batch, results, lock):
        """处理一批文件"""
        processed_count = 0
        
        with ThreadPoolExecutor(max_workers=min(4, len(batch))) as executor:
            futures = []
            
            for file_path, file_name, entry in batch:
                future = executor.submit(self._get_file_info, file_path, file_name, entry)
                futures.append(future)
            
            for future in futures:
                file_info = future.result()
                if file_info:
                    with lock:
                        results.append(file_info)
                    processed_count += 1
        
        return processed_count
    
    def _search_content(self, file_path, keyword, options):
        """搜索文件内容"""
        if not os.path.exists(file_path):
            return False
        
        try:
            # 添加文件大小限制，避免内存溢出
            file_size = os.path.getsize(file_path)
            max_size = 10 * 1024 * 1024  # 限制10MB
            if file_size > max_size:
                return False
            
            encodings = ['utf-8', 'gbk', 'latin-1']
            
            for encoding in encodings:
                try:
                    with open(file_path, 'r', encoding=encoding, errors='ignore') as f:
                        content = f.read()
                        
                        search_keyword = keyword if options.case_sensitive else keyword.lower()
                        compare_content = content if options.case_sensitive else content.lower()
                        
                        if options.use_regex:
                            try:
                                pattern = re.compile(search_keyword, re.IGNORECASE if not options.case_sensitive else 0)
                                return pattern.search(content) is not None
                            except re.error:
                                return False
                        else:
                            return search_keyword in compare_content
                        
                except UnicodeDecodeError:
                    continue
                except Exception:
                    continue
            
            return False
            
        except Exception:
            return False


class SizeCalculatorThread(QThread):
    sizeCalculated = pyqtSignal(float)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.is_running = True

    def run(self):
        total_size = 0
        
        try:
            for root, dirs, files in os.walk(self.path):
                if not self.is_running:
                    break
                    
                for file in files:
                    if not self.is_running:
                        break
                        
                    try:
                        file_path = os.path.join(root, file)
                        total_size += os.path.getsize(file_path)
                    except (PermissionError, OSError):
                        pass
                        
        except Exception as e:
            logger.error(f"计算大小错误: {e}")
            
        size_mb = total_size / (1024 * 1024)
        self.sizeCalculated.emit(size_mb)

    def stop(self):
        self.is_running = False


class DeleteThread(QThread):
    deleteProgress = pyqtSignal(int, int, str)
    deleteFinished = pyqtSignal(int, int)
    fileDeleted = pyqtSignal(str)

    def __init__(self, files):
        super().__init__()
        self.files = files
        self.is_running = True

    def run(self):
        success_count = 0
        total = len(self.files)
        
        for index, file_info in enumerate(self.files):
            if not self.is_running:
                break
                
            try:
                if os.path.exists(file_info['path']):
                    if sys.platform == 'win32':
                        # Windows: 使用 PowerShell 将文件移到回收站
                        path = file_info['path'].replace('\\', '\\\\')
                        ps_command = f'Add-Type -AssemblyName Microsoft.VisualBasic; [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile("{path}", "OnlyErrorDialogs", "SendToRecycleBin")'
                        result = subprocess.run(['powershell', '-Command', ps_command], 
                                           capture_output=True, text=True, timeout=30)
                        if result.returncode == 0:
                            success_count += 1
                            self.deleteProgress.emit(index + 1, total, f'已删除到回收站: {file_info["name"]}')
                            self.fileDeleted.emit(file_info['path'])
                        else:
                            self.deleteProgress.emit(index + 1, total, f'删除失败: {file_info["name"]} - {result.stderr}')
                    else:
                        # Linux/Mac: 使用 trash 命令
                        subprocess.run(['trash', file_info['path']], check=True, timeout=30)
                        success_count += 1
                        self.deleteProgress.emit(index + 1, total, f'已删除到回收站: {file_info["name"]}')
                        self.fileDeleted.emit(file_info['path'])
            except Exception as e:
                self.deleteProgress.emit(index + 1, total, f'删除失败: {file_info["name"]} - {str(e)}')
        
        self.deleteFinished.emit(success_count, total)

    def stop(self):
        self.is_running = False


class FileSearchTool(QMainWindow):
    def __init__(self):
        super().__init__()
        self.search_results = []
        self.selected_files = []
        self.current_preview_file = None
        self.max_results = 10000  # 限制最大结果数
        
        self.image_extensions = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.ico', '.tiff', '.webp'}
        self.text_extensions = {'.txt', '.py', '.js', '.html', '.css', '.json', '.xml', '.md', '.csv', '.log'}
        
        self.search_thread = None
        self.size_calculator_thread = None
        self.delete_thread = None
        self.current_theme = 'light'
        
        self.disk_detector = DiskTypeDetector()
        self.current_disk_type = 'generic'
        self.current_search_config = SearchConfigFactory.get_config('generic')
        
        # 配置文件路径
        self.config_file = os.path.join(os.path.dirname(__file__), 'app_config.json')
        
        # 文件类型可见性
        self.type_visibility = {}
        
        # 索引和历史记录
        self.indexer = FileIndexer()
        self.search_history = SearchHistory()
        self.use_index = False
        
        # 加载配置
        self.load_config()
        
        self.init_ui()
        self.apply_style()
    
    def load_search_history(self):
        """加载搜索历史（可选功能）"""
        # 这个方法用于未来扩展，目前为空
        pass
    
    def load_config(self):
        """加载配置文件"""
        try:
            if os.path.exists(self.config_file):
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    config = json.load(f)
                    
                # 恢复硬盘模式
                if 'disk_mode' in config:
                    self.current_disk_type = config['disk_mode']
                    self.current_search_config = SearchConfigFactory.get_config(self.current_disk_type)
                
                # 恢复主题
                if 'theme' in config:
                    self.current_theme = config['theme']
                
                # 恢复类型可见性
                if 'type_visibility' in config:
                    self.type_visibility = config['type_visibility']
                
                logger.info("配置加载成功")
        except Exception as e:
            logger.error(f"加载配置失败: {e}")
    
    def save_config(self):
        """保存配置文件"""
        try:
            config = {
                'disk_mode': self.current_disk_type,
                'theme': self.current_theme,
                'type_visibility': self.type_visibility
            }
            
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
            
            logger.info("配置保存成功")
        except Exception as e:
            logger.error(f"保存配置失败: {e}")

    def init_ui(self):
        self.setWindowTitle('文件管理搜索工具')
        
        # 设置窗口图标
        try:
            def get_resource_path(relative_path):
                # Get absolute path to resource, works for dev and for PyInstaller
                try:
                    # PyInstaller creates a temp folder and stores path in _MEIPASS
                    base_path = sys._MEIPASS
                except Exception:
                    # If not packaged, use script directory
                    base_path = os.path.dirname(os.path.abspath(__file__))
                return os.path.join(base_path, relative_path)
            
            icon_path = get_resource_path('image1.ico')
            if os.path.exists(icon_path):
                self.setWindowIcon(QIcon(icon_path))
            else:
                # Log warning if icon file not found
                print(f"Warning: Icon file not found: {icon_path}")
        except Exception as e:
            # Don't let icon loading failure crash the app
            print(f"Warning: Failed to set window icon: {e}")
        
        self.setGeometry(100, 100, 1600, 900)
        self.setMinimumSize(1400, 800)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setSpacing(10)
        main_layout.setContentsMargins(10, 10, 10, 10)

        search_group = QGroupBox('搜索设置')
        search_splitter = QSplitter(Qt.Horizontal)
        
        search_all_layout = QHBoxLayout()
        self.path_label = QLabel('搜索位置:')
        self.path_input = QLineEdit()
        self.path_input.setPlaceholderText('选择要搜索的文件夹...')
        self.path_input.setMinimumWidth(200)
        
        self.browse_button = QPushButton('浏览...')
        self.browse_button.clicked.connect(self.browse_folder)
        
        self.search_all_button = QPushButton('搜索')
        self.search_all_button.setMinimumWidth(120)
        self.search_all_button.clicked.connect(self.search_all_files)
        
        search_all_layout.addWidget(self.path_label)
        search_all_layout.addWidget(self.path_input)
        search_all_layout.addWidget(self.browse_button)
        search_all_layout.addWidget(self.search_all_button)
        
        search_all_widget = QWidget()
        search_all_widget.setLayout(search_all_layout)
        search_splitter.addWidget(search_all_widget)
        
        search_keyword_layout = QHBoxLayout()
        self.keyword_label = QLabel('关键字:')
        self.keyword_input = QLineEdit()
        self.keyword_input.setPlaceholderText('支持格式：X、XX、X-X、*X*、*.XX')
        self.keyword_input.setMinimumWidth(150)
        
        self.search_keyword_button = QPushButton('按关键字搜索')
        self.search_keyword_button.setMinimumWidth(120)
        self.search_keyword_button.clicked.connect(self.start_search)
        
        self.stop_button = QPushButton('停止')
        self.stop_button.setEnabled(False)
        self.stop_button.setMinimumWidth(100)
        self.stop_button.clicked.connect(self.stop_search)
        
        search_keyword_layout.addWidget(self.keyword_label)
        search_keyword_layout.addWidget(self.keyword_input)
        search_keyword_layout.addWidget(self.search_keyword_button)
        search_keyword_layout.addWidget(self.stop_button)
        
        search_keyword_widget = QWidget()
        search_keyword_widget.setLayout(search_keyword_layout)
        search_splitter.addWidget(search_keyword_widget)
        
        search_splitter.setStretchFactor(0, 2)
        search_splitter.setStretchFactor(1, 1)
        search_splitter.setHandleWidth(0)
        
        search_layout = QVBoxLayout()
        search_layout.setSpacing(5)
        search_layout.setContentsMargins(5, 5, 5, 5)
        search_layout.addWidget(search_splitter)
        search_group.setLayout(search_layout)
        
        main_layout.addWidget(search_group)

        main_splitter = QSplitter(Qt.Horizontal)
        
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        
        file_type_group = QGroupBox('文件类型统计')
        file_type_layout = QVBoxLayout()
        
        self.file_type_table = QTableWidget()
        self.file_type_table.setColumnCount(3)
        self.file_type_table.setHorizontalHeaderLabels(['文件类型', '数量', '显示'])
        self.file_type_table.horizontalHeader().setStretchLastSection(False)
        self.file_type_table.verticalHeader().setVisible(False)
        self.file_type_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.file_type_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.file_type_table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.file_type_table.setMinimumWidth(180)
        self.file_type_table.setColumnWidth(0, 50)
        self.file_type_table.setColumnWidth(1, 80)
        self.file_type_table.setColumnWidth(2, 35)
        self.file_type_table.setMinimumHeight(462)
        
        file_type_layout.addWidget(self.file_type_table)
        file_type_group.setLayout(file_type_layout)
        
        left_layout.addWidget(file_type_group)
        
        theme_group = QGroupBox('主题设置')
        theme_layout = QVBoxLayout()
        
        self.light_theme_button = QPushButton('☀️ 明亮模式')
        self.light_theme_button.setCheckable(True)
        self.light_theme_button.setChecked(True)
        self.light_theme_button.clicked.connect(lambda: self.set_theme('light'))
        
        self.dark_theme_button = QPushButton('🌙 暗黑模式')
        self.dark_theme_button.setCheckable(True)
        self.dark_theme_button.clicked.connect(lambda: self.set_theme('dark'))
        
        self.elegant_theme_button = QPushButton('🌸 优雅模式')
        self.elegant_theme_button.setCheckable(True)
        self.elegant_theme_button.clicked.connect(lambda: self.set_theme('elegant'))
        
        theme_layout.addWidget(self.light_theme_button)
        theme_layout.addWidget(self.dark_theme_button)
        theme_layout.addWidget(self.elegant_theme_button)
        theme_group.setLayout(theme_layout)
        
        left_layout.addWidget(theme_group)
        left_layout.addStretch()
        
        right_splitter = QSplitter(Qt.Horizontal)
        
        result_panel = QWidget()
        result_layout = QVBoxLayout(result_panel)
        result_layout.setContentsMargins(0, 0, 0, 0)
        
        result_group = QGroupBox('搜索结果')
        result_table_layout = QVBoxLayout()
        
        self.result_table = QTableWidget()
        self.result_table.setColumnCount(5)
        self.result_table.setHorizontalHeaderLabels(['文件名', '路径', '大小', '修改日期', '文件类型'])
        self.result_table.horizontalHeader().setStretchLastSection(False)
        self.result_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.result_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.result_table.customContextMenuRequested.connect(self.show_context_menu)
        self.result_table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.result_table.itemSelectionChanged.connect(self.on_selection_changed)
        self.result_table.setSortingEnabled(True)
        
        # 设置列宽为可交互调整模式
        for col in range(5):
            self.result_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.Interactive)
        
        result_table_layout.addWidget(self.result_table)
        result_group.setLayout(result_table_layout)
        
        result_layout.addWidget(result_group)
        
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        
        operation_group = QGroupBox('文件操作')
        operation_layout = QVBoxLayout()
        
        dest_label = QLabel('目标位置:')
        self.dest_input = QLineEdit()
        self.dest_input.setPlaceholderText('选择移动/复制的目标文件夹...')
        
        dest_browse_button = QPushButton('浏览...')
        dest_browse_button.clicked.connect(self.browse_dest_folder)
        
        dest_layout = QHBoxLayout()
        dest_layout.addWidget(dest_label)
        dest_layout.addWidget(self.dest_input)
        dest_layout.addWidget(dest_browse_button)
        
        move_button = QPushButton('移动选中的文件')
        move_button.clicked.connect(self.move_files)
        
        copy_button = QPushButton('复制选中的文件')
        copy_button.clicked.connect(self.copy_files)
        
        operation_layout.addLayout(dest_layout)
        operation_layout.addWidget(move_button)
        operation_layout.addWidget(copy_button)
        operation_group.setLayout(operation_layout)
        
        log_group = QGroupBox('操作日志')
        log_layout = QVBoxLayout()
        
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumHeight(250)
        
        log_layout.addWidget(self.log_text)
        log_group.setLayout(log_layout)
        
        preview_group = QGroupBox('文件预览')
        preview_container_layout = QVBoxLayout()
        
        self.preview_checkbox = QCheckBox('启用预览')
        self.preview_checkbox.setChecked(True)
        self.preview_checkbox.stateChanged.connect(self.toggle_auto_preview)
        
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(True)
        
        self.preview_container = QWidget()
        self.preview_container_layout = QVBoxLayout(self.preview_container)
        self.preview_container_layout.setContentsMargins(5, 5, 5, 5)
        
        self.image_preview_label = QLabel()
        self.image_preview_label.setAlignment(Qt.AlignCenter)
        self.image_preview_label.setMinimumSize(150, 150)
        self.image_preview_label.setText("选择文件后自动预览")
        self.image_preview_label.setScaledContents(False)
        
        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setVisible(False)
        self.preview_text.setMinimumHeight(200)
        
        self.preview_container_layout.addWidget(self.image_preview_label)
        self.preview_container_layout.addWidget(self.preview_text)
        
        self.preview_scroll.setWidget(self.preview_container)
        
        preview_container_layout.addWidget(self.preview_checkbox)
        preview_container_layout.addWidget(self.preview_scroll)
        preview_group.setLayout(preview_container_layout)
        
        right_layout.addWidget(operation_group)
        right_layout.addWidget(log_group)
        right_layout.addWidget(preview_group)
        
        right_splitter.addWidget(result_panel)
        right_splitter.addWidget(right_panel)
        right_splitter.setStretchFactor(0, 4)
        right_splitter.setStretchFactor(1, 1)
        
        main_splitter.addWidget(left_panel)
        main_splitter.addWidget(right_splitter)
        main_splitter.setStretchFactor(0, 1)
        main_splitter.setStretchFactor(1, 4)
        
        main_layout.addWidget(main_splitter, 1)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)
        
        status_layout = QHBoxLayout()
        
        self.status_label = QLabel('就绪')
        status_layout.addWidget(self.status_label)
        
        status_layout.addStretch()
        
        self.disk_info_label = QLabel('硬盘: 未检测')
        self.disk_info_label.setStyleSheet("color: #42A5F5; font-weight: bold;")
        status_layout.addWidget(self.disk_info_label)
        
        self.config_info_label = QLabel('配置: 4线程, 100批次')
        self.config_info_label.setStyleSheet("color: #666; font-size: 10px;")
        status_layout.addWidget(self.config_info_label)
        
        status_layout.addStretch()
        
        self.path_size_label = QLabel('路径大小: -- MB')
        status_layout.addWidget(self.path_size_label)
        
        main_layout.addLayout(status_layout)

    def showEvent(self, event):
        """窗口显示时设置搜索栏宽度和结果表格列宽"""
        super().showEvent(event)
        
        search_width = self.width() * 2 // 3
        search_group = self.findChild(QGroupBox, '搜索设置')
        if search_group:
            search_group.setMaximumWidth(search_width)
            search_group.setMinimumWidth(search_width)
        
        self.update_result_table_columns()
    
    def resizeEvent(self, event):
        """窗口大小改变时更新结果表格列宽"""
        super().resizeEvent(event)
        self.update_result_table_columns()
    
    def update_result_table_columns(self):
        """更新结果表格列宽"""
        total_width = self.result_table.width()
        if total_width > 0:
            self.result_table.setColumnWidth(0, total_width * 3 // 10)
            self.result_table.setColumnWidth(1, total_width * 4 // 10)
            self.result_table.setColumnWidth(2, total_width * 1 // 10)
            self.result_table.setColumnWidth(3, total_width * 1 // 10)
            self.result_table.setColumnWidth(4, total_width * 1 // 10)

    def apply_style(self):
        self.set_theme(self.current_theme)
    
    def set_theme(self, theme):
        self.current_theme = theme
        
        if theme == 'light':
            self.light_theme_button.setChecked(True)
            self.dark_theme_button.setChecked(False)
            self.elegant_theme_button.setChecked(False)
            style = """
                QMainWindow {
                    background-color: #f5f5f5;
                }
                QGroupBox {
                    font-weight: bold;
                    border: 2px solid #cccccc;
                    border-radius: 5px;
                    margin-top: 10px;
                    padding-top: 10px;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 10px;
                    padding: 0 5px;
                }
                QPushButton {
                    background-color: #99CCFF;
                    color: #ffffff;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 4px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #88BBEE;
                }
                QPushButton:pressed {
                    background-color: #77AADD;
                }
                QPushButton:disabled {
                    background-color: #cccccc;
                }
                QPushButton:checked {
                    background-color: #42A5F5;
                    color: white;
                }
                QLineEdit {
                    padding: 6px;
                    border: 1px solid #cccccc;
                    border-radius: 4px;
                    background-color: white;
                }
                QLineEdit:focus {
                    border: 2px solid #42A5F5;
                }
                QTableWidget {
                    background-color: white;
                    border: 1px solid #cccccc;
                    border-radius: 4px;
                    gridline-color: #e0e0e0;
                }
                QTableWidget::item:selected {
                    background-color: #42A5F5;
                    color: white;
                }
                QHeaderView::section {
                    background-color: #e0e0e0;
                    padding: 6px;
                    border: none;
                    border-right: 1px solid #cccccc;
                    border-bottom: 1px solid #cccccc;
                    font-weight: bold;
                }
                QTextEdit {
                    background-color: white;
                    border: 1px solid #cccccc;
                    border-radius: 4px;
                    padding: 6px;
                }
                QLabel {
                    color: #333333;
                }
                QProgressBar {
                    border: 2px solid #cccccc;
                    border-radius: 5px;
                    text-align: center;
                }
                QProgressBar::chunk {
                    background-color: #42A5F5;
                }
                QCheckBox {
                    color: #333333;
                    background-color: transparent;
                }
                QCheckBox::indicator {
                    background-color: #ffffff;
                    border: 1px solid #cccccc;
                    border-radius: 3px;
                    width: 18px;
                    height: 18px;
                }
                QCheckBox::indicator:checked {
                    background-color: #42A5F5;
                    border: 1px solid #42A5F5;
                    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxOCIgaGVpZ2h0PSIxOCIgdmlld0JveD0iMCAwIDE4IDE4Ij48cGF0aCBkPSJNMyA5bDMgM2w3LTciIGZpbGw9Im5vbmUiIHN0cm9rZT0id2hpdGUiIHN0cm9rZS13aWR0aD0iMiIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+PC9zdmc+);
                }
                QCheckBox::indicator:checked:hover {
                    background-color: #1E88E5;
                    border: 1px solid #1E88E5;
                }
                QScrollArea {
                    border: 1px solid #cccccc;
                    border-radius: 4px;
                    background-color: white;
                }
            """
        elif theme == 'elegant':
            self.light_theme_button.setChecked(False)
            self.dark_theme_button.setChecked(False)
            self.elegant_theme_button.setChecked(True)
            style = """
                QMainWindow {
                    background-color: #FFF0F5;
                }
                QMenuBar {
                    background-color: #FFF0F5;
                    color: #666666;
                    border: none;
                }
                QMenuBar::item {
                    background-color: #FFF0F5;
                    color: #666666;
                    padding: 8px 12px;
                }
                QMenuBar::item:selected {
                    background-color: #FFE6F0;
                }
                QWidget {
                    background-color: #FFF0F5;
                    color: #666666;
                }
                QGroupBox {
                    font-weight: bold;
                    border: 2px solid #FFB7C5;
                    border-radius: 5px;
                    margin-top: 10px;
                    padding-top: 10px;
                    color: #666666;
                    background-color: #FFF0F5;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 10px;
                    padding: 0 5px;
                    color: #666666;
                }
                QPushButton {
                    background-color: #FFB7C5;
                    color: #ffffff;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 4px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #FFA5B5;
                }
                QPushButton:pressed {
                    background-color: #FF99A5;
                }
                QPushButton:disabled {
                    background-color: #FFD0D8;
                    color: #999999;
                }
                QPushButton:checked {
                    background-color: #FF8F9F;
                }
                QLineEdit {
                    padding: 6px;
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    background-color: #FFE6F0;
                    color: #666666;
                }
                QLineEdit:focus {
                    border: 2px solid #FFB7C5;
                }
                QTableWidget {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    gridline-color: #FFD0D8;
                    color: #666666;
                }
                QTableWidget::item:selected {
                    background-color: #FFB7C5;
                    color: white;
                }
                QHeaderView::section {
                    background-color: #FFB7C5;
                    padding: 6px;
                    border: none;
                    border-right: 1px solid #FFD0D8;
                    border-bottom: 1px solid #FFD0D8;
                    font-weight: bold;
                    color: #666666;
                }
                QTextEdit {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    padding: 6px;
                    color: #666666;
                }
                QLabel {
                    color: #666666;
                    background-color: transparent;
                }
                QProgressBar {
                    border: 2px solid #FFB7C5;
                    border-radius: 5px;
                    text-align: center;
                    background-color: #FFE6F0;
                    color: #666666;
                }
                QProgressBar::chunk {
                    background-color: #FFB7C5;
                }
                QCheckBox {
                    color: #666666;
                    background-color: transparent;
                }
                QCheckBox::indicator {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 3px;
                    width: 18px;
                    height: 18px;
                }
                QCheckBox::indicator:checked {
                    background-color: #FFB7C5;
                    border: 1px solid #FFB7C5;
                    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxOCIgaGVpZ2h0PSIxOCIgdmlld0JveD0iMCAwIDE4IDE4Ij48cGF0aCBkPSJNMyA5bDMgM2w3LTciIGZpbGw9Im5vbmUiIHN0cm9rZT0id2hpdGUiIHN0cm9rZS13aWR0aD0iMiIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+PC9zdmc+);
                }
                QCheckBox::indicator:checked:hover {
                    background-color: #FFA5B5;
                    border: 1px solid #FFA5B5;
                }
                QScrollArea {
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    background-color: #FFE6F0;
                }
                QRadioButton {
                    color: #666666;
                    background-color: transparent;
                }
                QRadioButton::indicator {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 3px;
                    width: 18px;
                    height: 18px;
                }
                QRadioButton::indicator:checked {
                    background-color: #FFB7C5;
                    border: 1px solid #FFB7C5;
                    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxOCIgaGVpZ2h0PSIxOCIgdmlld0JveD0iMCAwIDE4IDE4Ij48cGF0aCBkPSJNMyA5bDMgM2w3LTciIGZpbGw9Im5vbmUiIHN0cm9rZT0id2hpdGUiIHN0cm9rZS13aWR0aD0iMiIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+PC9zdmc+);
                }
                QRadioButton::indicator:checked:hover {
                    background-color: #FFA5B5;
                    border: 1px solid #FFA5B5;
                }
                QComboBox {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    padding: 6px;
                    color: #666666;
                }
                QComboBox::drop-down {
                    border: none;
                }
                QComboBox::down-arrow {
                    image: none;
                    border-left: 5px solid transparent;
                    border-right: 5px solid transparent;
                    border-top: 5px solid #666666;
                }
                QComboBox QAbstractItemView {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    selection-background-color: #FFB7C5;
                    selection-color: white;
                    color: #666666;
                }
                QSpinBox {
                    background-color: #FFE6F0;
                    border: 1px solid #FFB7C5;
                    border-radius: 4px;
                    padding: 6px;
                    color: #666666;
                }
                QSpinBox::up-button, QSpinBox::down-button {
                    background-color: #FFB7C5;
                    border: none;
                    width: 20px;
                }
                QSpinBox::up-button:hover, QSpinBox::down-button:hover {
                    background-color: #FFA5B5;
                }
                QTabWidget::pane {
                    border: 1px solid #FFB7C5;
                    background-color: #FFE6F0;
                }
                QTabBar::tab {
                    background-color: #FFE0E8;
                    color: #666666;
                    padding: 8px 16px;
                    border: 1px solid #FFB7C5;
                    border-bottom: none;
                }
                QTabBar::tab:selected {
                    background-color: #FFE6F0;
                }
                QTabBar::tab:hover {
                    background-color: #FFD8E0;
                }
                QMenu {
                    background-color: #FFE6F0;
                    color: #666666;
                    border: 1px solid #FFB7C5;
                }
                QMenu::item {
                    padding: 8px 32px;
                }
                QMenu::item:selected {
                    background-color: #FFB7C5;
                }
                QMenu::separator {
                    height: 1px;
                    background-color: #FFB7C5;
                }
                QFileDialog {
                    background-color: #FFF0F5;
                }
                QFileDialog QTableView {
                    background-color: #FFE6F0;
                    color: #666666;
                    gridline-color: #FFB7C5;
                }
                QFileDialog QListView {
                    background-color: #FFE6F0;
                    color: #666666;
                }
                QFileDialog QLineEdit {
                    background-color: #FFE6F0;
                    color: #666666;
                    border: 1px solid #FFB7C5;
                }
                QMessageBox {
                    background-color: #FFF0F5;
                }
                QMessageBox QLabel {
                    color: #666666;
                }
                QMessageBox QPushButton {
                    background-color: #FFB7C5;
                    color: #ffffff;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 4px;
                    font-weight: bold;
                }
                QMessageBox QPushButton:hover {
                    background-color: #FFA5B5;
                }
                QSplitter::handle {
                    background-color: #FFB7C5;
                }
                QSplitter::handle:hover {
                    background-color: #FFA5B5;
                }
            """
        else:
            self.light_theme_button.setChecked(False)
            self.dark_theme_button.setChecked(True)
            self.elegant_theme_button.setChecked(False)
            style = """
                QMainWindow {
                    background-color: #1a1a1a;
                }
                QMenuBar {
                    background-color: #1a1a1a;
                    color: #ffffff;
                    border: none;
                }
                QMenuBar::item {
                    background-color: #1a1a1a;
                    color: #ffffff;
                    padding: 8px 12px;
                }
                QMenuBar::item:selected {
                    background-color: #2b2b2b;
                }
                QWidget {
                    background-color: #1a1a1a;
                    color: #ffffff;
                }
                QGroupBox {
                    font-weight: bold;
                    border: 2px solid #404040;
                    border-radius: 5px;
                    margin-top: 10px;
                    padding-top: 10px;
                    color: #ffffff;
                    background-color: #1a1a1a;
                }
                QGroupBox::title {
                    subcontrol-origin: margin;
                    left: 10px;
                    padding: 0 5px;
                    color: #ffffff;
                }
                QPushButton {
                    background-color: #999999;
                    color: #1a1a1a;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 4px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background-color: #888888;
                }
                QPushButton:pressed {
                    background-color: #777777;
                }
                QPushButton:disabled {
                    background-color: #404040;
                    color: #808080;
                }
                QPushButton:checked {
                    background-color: #666666;
                }
                QLineEdit {
                    padding: 6px;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    background-color: #2b2b2b;
                    color: #ffffff;
                }
                QLineEdit:focus {
                    border: 2px solid #64B5F6;
                }
                QTableWidget {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    gridline-color: #404040;
                    color: #ffffff;
                    selection-background-color: #64B5F6;
                    selection-color: white;
                }
                QTableWidget::item:selected {
                    background-color: #64B5F6;
                    color: white;
                }
                QHeaderView::section {
                    background-color: #404040;
                    padding: 6px;
                    border: none;
                    border-right: 1px solid #505050;
                    border-bottom: 1px solid #505050;
                    font-weight: bold;
                    color: #ffffff;
                }
                QTextEdit {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    padding: 6px;
                    color: #ffffff;
                }
                QLabel {
                    color: #ffffff;
                    background-color: transparent;
                }
                QProgressBar {
                    border: 2px solid #404040;
                    border-radius: 5px;
                    text-align: center;
                    background-color: #2b2b2b;
                    color: #ffffff;
                }
                QProgressBar::chunk {
                    background-color: #64B5F6;
                }
                QCheckBox {
                    color: #ffffff;
                    background-color: transparent;
                }
                QCheckBox::indicator {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 3px;
                    width: 18px;
                    height: 18px;
                }
                QCheckBox::indicator:checked {
                    background-color: #666666;
                    border: 1px solid #666666;
                    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxOCIgaGVpZ2h0PSIxOCIgdmlld0JveD0iMCAwIDE4IDE4Ij48cGF0aCBkPSJNMyA5bDMgM2w3LTciIGZpbGw9Im5vbmUiIHN0cm9rZT0id2hpdGUiIHN0cm9rZS13aWR0aD0iMiIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+PC9zdmc+);
                }
                QCheckBox::indicator:checked:hover {
                    background-color: #555555;
                    border: 1px solid #555555;
                }
                QScrollArea {
                    border: 1px solid #404040;
                    border-radius: 4px;
                    background-color: #2b2b2b;
                }
                QRadioButton {
                    color: #ffffff;
                    background-color: transparent;
                }
                QRadioButton::indicator {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 3px;
                    width: 18px;
                    height: 18px;
                }
                QRadioButton::indicator:checked {
                    background-color: #666666;
                    border: 1px solid #666666;
                    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxOCIgaGVpZ2h0PSIxOCIgdmlld0JveD0iMCAwIDE4IDE4Ij48cGF0aCBkPSJNMyA5bDMgM2w3LTciIGZpbGw9Im5vbmUiIHN0cm9rZT0id2hpdGUiIHN0cm9rZS13aWR0aD0iMiIgc3Ryb2tlLWxpbmVjYXA9InJvdW5kIiBzdHJva2UtbGluZWpvaW49InJvdW5kIi8+PC9zdmc+);
                }
                QRadioButton::indicator:checked:hover {
                    background-color: #555555;
                    border: 1px solid #555555;
                }
                QComboBox {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    padding: 6px;
                    color: #ffffff;
                }
                QComboBox::drop-down {
                    border: none;
                }
                QComboBox::down-arrow {
                    image: none;
                    border-left: 5px solid transparent;
                    border-right: 5px solid transparent;
                    border-top: 5px solid #ffffff;
                }
                QComboBox QAbstractItemView {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    selection-background-color: #64B5F6;
                    selection-color: white;
                    color: #ffffff;
                }
                QSpinBox {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    padding: 6px;
                    color: #ffffff;
                }
                QSpinBox::up-button, QSpinBox::down-button {
                    background-color: #404040;
                    border: none;
                }
                QDateEdit {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    border-radius: 4px;
                    padding: 6px;
                    color: #ffffff;
                }
                QDateEdit::drop-down {
                    border: none;
                }
                QDateEdit QAbstractItemView {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    selection-background-color: #64B5F6;
                    selection-color: white;
                    color: #ffffff;
                }
                QTabWidget::pane {
                    border: 1px solid #404040;
                    background-color: #2b2b2b;
                }
                QTabBar::tab {
                    background-color: #1a1a1a;
                    color: #ffffff;
                    border: 1px solid #404040;
                    border-bottom: none;
                    padding: 8px 16px;
                    margin-right: 2px;
                }
                QTabBar::tab:selected {
                    background-color: #2b2b2b;
                    border-bottom: 2px solid #64B5F6;
                }
                QTabBar::tab:hover {
                    background-color: #2b2b2b;
                }
                QMenu {
                    background-color: #2b2b2b;
                    border: 1px solid #404040;
                    color: #ffffff;
                }
                QMenu::item {
                    padding: 8px 32px;
                }
                QMenu::item:selected {
                    background-color: #64B5F6;
                }
                QMenu::separator {
                    height: 1px;
                    background-color: #404040;
                }
                QFileDialog {
                    background-color: #1a1a1a;
                }
                QFileDialog QTableView {
                    background-color: #2b2b2b;
                    color: #ffffff;
                    gridline-color: #404040;
                }
                QFileDialog QListView {
                    background-color: #2b2b2b;
                    color: #ffffff;
                }
                QFileDialog QLineEdit {
                    background-color: #2b2b2b;
                    color: #ffffff;
                    border: 1px solid #404040;
                }
                QMessageBox {
                    background-color: #1a1a1a;
                }
                QMessageBox QLabel {
                    color: #ffffff;
                }
                QMessageBox QPushButton {
                    background-color: #B0C4DE;
                    color: #1a1a1a;
                    border: none;
                    padding: 8px 16px;
                    border-radius: 4px;
                    font-weight: bold;
                }
                QMessageBox QPushButton:hover {
                    background-color: #A0B4CD;
                }
                QSplitter::handle {
                    background-color: #404040;
                }
                QSplitter::handle:hover {
                    background-color: #505050;
                }
            """
        
        self.setStyleSheet(style)

    def browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '选择搜索文件夹')
        if folder:
            self.path_input.setText(folder)
            self.calculate_path_size(folder)
            self.detect_disk_type(folder)

    def detect_disk_type(self, path):
        """检测硬盘类型并更新UI"""
        self.disk_info_label.setText('硬盘: 检测中...')
        
        disk_type = self.disk_detector.get_disk_type(path)
        self.current_disk_type = disk_type
        self.current_search_config = SearchConfigFactory.get_config(disk_type)
        
        disk_info = self.disk_detector.get_disk_type_info(disk_type)
        performance_info = SearchConfigFactory.get_performance_estimate(disk_type)
        
        self.disk_info_label.setText(f"硬盘: {disk_info['icon']} {disk_info['name']}")
        self.config_info_label.setText(f"配置: {self.current_search_config.get_description()}")
        self.update_performance_info(disk_type, performance_info)
        
        self.log_text.append(f"[优化] 检测到硬盘类型: {disk_info['name']}")
        self.log_text.append(f"[优化] 使用配置: {self.current_search_config.get_description()}")

    def calculate_path_size(self, path):
        if self.size_calculator_thread and self.size_calculator_thread.isRunning():
            self.size_calculator_thread.stop()
            self.size_calculator_thread.wait()
        
        self.path_size_label.setText('路径大小: 计算中...')
        self.size_calculator_thread = SizeCalculatorThread(path)
        self.size_calculator_thread.sizeCalculated.connect(self.on_path_size_calculated)
        self.size_calculator_thread.start()
    
    def on_path_size_calculated(self, size_mb):
        self.path_size_label.setText(f'路径大小: {size_mb:.2f} MB')
    
    def update_performance_info(self, disk_type, performance_info):
        """更新状态栏性能信息"""
        disk_info = self.disk_detector.get_disk_type_info(disk_type)
        
        # 读写速度
        speed_info = {
            'hdd': '读取: ~100MB/s, 写入: ~80MB/s',
            'ssd': '读取: ~500MB/s, 写入: ~400MB/s',
            'nvme': '读取: ~3000MB/s, 写入: ~2000MB/s',
            'network': '受网络限制',
            'usb': '读取: ~30MB/s, 写入: ~20MB/s',
            'generic': '中等速度',
            'unknown': '未知速度'
        }
        
        # 预计搜索时间（基于10000个文件）
        time_estimate = {
            'hdd': '~3-5分钟',
            'ssd': '~30-60秒',
            'nvme': '~10-20秒',
            'network': '受网络影响',
            'usb': '~2-3分钟',
            'generic': '~1-2分钟',
            'unknown': '~1-2分钟'
        }
        
        # 优化效果对比
        improvement_text = f"提升 {performance_info['improvement']} - {performance_info['description']}"
        
        # 更新状态栏
        status_text = f"{disk_info['name']} | {speed_info.get(disk_type, '未知')} | 预计: {time_estimate.get(disk_type, '未知')} | {improvement_text}"
        self.status_label.setText(status_text)

    def browse_dest_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '选择目标文件夹')
        if folder:
            self.dest_input.setText(folder)

    def search_all_files(self):
        search_path = self.path_input.text().strip()
        
        if not search_path:
            QMessageBox.warning(self, '警告', '请选择搜索位置！')
            return
            
        if not os.path.exists(search_path):
            QMessageBox.warning(self, '警告', '搜索位置不存在！')
            return
            
        self.search_all_button.setEnabled(False)
        self.search_keyword_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.status_label.setText('正在搜索所有文件...')
        
        self.result_table.setRowCount(0)
        self.file_type_table.setRowCount(0)
        self.search_results = []
        
        self.search_thread = SearchThread(search_path, '', search_config=self.current_search_config)
        self.search_thread.searchFinished.connect(self.on_search_finished)
        self.search_thread.searchProgress.connect(self.on_search_progress)
        self.search_thread.start()

    def start_search(self):
        search_path = self.path_input.text().strip()
        keyword = self.keyword_input.text().strip()
        
        if not search_path:
            QMessageBox.warning(self, '警告', '请选择搜索位置！')
            return
            
        if not keyword:
            QMessageBox.warning(self, '警告', '请输入搜索关键字！')
            return
            
        if not os.path.exists(search_path):
            QMessageBox.warning(self, '警告', '搜索位置不存在！')
            return
            
        self.search_all_button.setEnabled(False)
        self.search_keyword_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.status_label.setText('正在搜索...')
        
        self.result_table.setRowCount(0)
        self.file_type_table.setRowCount(0)
        self.search_results = []
        
        self.search_thread = SearchThread(search_path, keyword, search_config=self.current_search_config)
        self.search_thread.searchFinished.connect(self.on_search_finished)
        self.search_thread.searchProgress.connect(self.on_search_progress)
        self.search_thread.start()

    def stop_search(self):
        if self.search_thread and self.search_thread.isRunning():
            self.search_thread.stop()
            self.search_thread.wait()
            self.status_label.setText('搜索已停止')
            self.search_all_button.setEnabled(True)
            self.search_keyword_button.setEnabled(True)
            self.stop_button.setEnabled(False)
            self.progress_bar.setVisible(False)

    def on_search_finished(self, results):
        # 应用结果数量限制
        if len(results) > self.max_results:
            limited_results = results[:self.max_results]
            self.search_results = limited_results
            self.display_results(limited_results)
            self.status_label.setText(f'搜索完成，共找到 {len(results)} 个文件 (显示前 {self.max_results} 个)')
        else:
            self.search_results = results
            self.display_results(results)
            self.status_label.setText(f'搜索完成，共找到 {len(results)} 个文件')
        
        self.search_all_button.setEnabled(True)
        self.search_keyword_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.progress_bar.setVisible(False)
        
        # 保存搜索历史
        try:
            keyword = self.keyword_input.text().strip()
            search_path = self.path_input.text().strip()
            if keyword and search_path:
                self.search_history.add_search(
                    keyword=keyword,
                    search_path=search_path,
                    result_count=len(results)
                )
        except Exception as e:
            logger.warning(f"保存搜索历史失败: {e}")

    def on_search_progress(self, count, path):
        self.progress_bar.setValue(count % 100)
        self.status_label.setText(f'正在搜索: {path}')

    def display_results(self, results):
        self.result_table.setSortingEnabled(False)
        self.result_table.setRowCount(len(results))
        
        for row, file_info in enumerate(results):
            name_item = QTableWidgetItem(file_info['name'])
            name_item.setData(Qt.UserRole, file_info['name'])
            self.result_table.setItem(row, 0, name_item)
            
            path_item = QTableWidgetItem(file_info['path'])
            path_item.setData(Qt.UserRole, file_info['path'])
            self.result_table.setItem(row, 1, path_item)
            
            size_item = QTableWidgetItem(file_info['size'])
            size_item.setData(Qt.UserRole, self.parse_size(file_info['size']))
            self.result_table.setItem(row, 2, size_item)
            
            date_item = QTableWidgetItem(file_info['date'])
            date_item.setData(Qt.UserRole, self.parse_date(file_info['date']))
            self.result_table.setItem(row, 3, date_item)
            
            type_item = QTableWidgetItem(file_info['type'])
            type_item.setData(Qt.UserRole, file_info['type'])
            self.result_table.setItem(row, 4, type_item)
        
        self.result_table.setSortingEnabled(True)
        self.update_file_type_stats(results)
        self.filter_results_by_type()
    
    def parse_size(self, size_str):
        try:
            size_str = size_str.replace(' ', '')
            if 'TB' in size_str:
                return float(size_str.replace('TB', '')) * 1024 * 1024 * 1024 * 1024
            elif 'GB' in size_str:
                return float(size_str.replace('GB', '')) * 1024 * 1024 * 1024
            elif 'MB' in size_str:
                return float(size_str.replace('MB', '')) * 1024 * 1024
            elif 'KB' in size_str:
                return float(size_str.replace('KB', '')) * 1024
            else:
                return float(size_str.replace('B', ''))
        except:
            return 0
    
    def parse_date(self, date_str):
        try:
            return datetime.strptime(date_str, '%Y-%m-%d %H:%M:%S').timestamp()
        except:
            return 0

    def update_file_type_stats(self, results):
        type_counts = {}
        
        for file_info in results:
            file_type = file_info['type']
            type_counts[file_type] = type_counts.get(file_type, 0) + 1
        
        file_types = ['dwg', '文档类', 'pdf', 'ppt', '图像类', '声音类', '影像类', 'skp', 'bak', '压缩包', '安装文件', '其它类']
        
        self.file_type_table.setRowCount(len(file_types))
        
        for row, file_type in enumerate(file_types):
            count = type_counts.get(file_type, 0)
            self.file_type_table.setItem(row, 0, QTableWidgetItem(file_type))
            self.file_type_table.setItem(row, 1, QTableWidgetItem(str(count)))
            
            checkbox = QCheckBox()
            checkbox.setChecked(True)
            checkbox.stateChanged.connect(lambda state, ft=file_type: self.on_visibility_changed(ft, state))
            self.file_type_table.setCellWidget(row, 2, checkbox)
            
            if file_type not in self.type_visibility:
                self.type_visibility[file_type] = True
        
        self.file_type_table.resizeRowsToContents()
    
    def update_file_type_stats_from_table(self):
        type_counts = {}
        
        for row in range(self.result_table.rowCount()):
            type_item = self.result_table.item(row, 4)
            if type_item:
                file_type = type_item.text()
                type_counts[file_type] = type_counts.get(file_type, 0) + 1
        
        file_types = ['dwg', '文档类', 'pdf', 'ppt', '图像类', '声音类', '影像类', 'skp', 'bak', '压缩包', '安装文件', '其它类']
        
        self.file_type_table.setRowCount(len(file_types))
        
        for row, file_type in enumerate(file_types):
            count = type_counts.get(file_type, 0)
            self.file_type_table.setItem(row, 0, QTableWidgetItem(file_type))
            self.file_type_table.setItem(row, 1, QTableWidgetItem(str(count)))
            
            checkbox = QCheckBox()
            checkbox.setChecked(self.type_visibility.get(file_type, True))
            checkbox.stateChanged.connect(lambda state, ft=file_type: self.on_visibility_changed(ft, state))
            self.file_type_table.setCellWidget(row, 2, checkbox)
        
        self.file_type_table.resizeRowsToContents()

    def on_visibility_changed(self, file_type, state):
        """勾选框状态改变时过滤搜索结果"""
        is_visible = (state == Qt.Checked)
        self.type_visibility[file_type] = is_visible
        self.filter_results_by_type()
    
    def filter_results_by_type(self):
        """根据文件类型过滤搜索结果"""
        self.result_table.setUpdatesEnabled(False)
        
        try:
            for row in range(self.result_table.rowCount()):
                type_item = self.result_table.item(row, 4)
                if type_item:
                    file_type = type_item.text()
                    is_visible = self.type_visibility.get(file_type, True)
                    self.result_table.setRowHidden(row, not is_visible)
        finally:
            self.result_table.setUpdatesEnabled(True)

    def show_context_menu(self, position):
        selected_items = self.result_table.selectedItems()
        if not selected_items:
            return
            
        menu = QMenu()
        
        detail_action = QAction('详细信息', self)
        detail_action.triggered.connect(self.show_file_detail)
        menu.addAction(detail_action)
        
        menu.addSeparator()
        
        open_folder_action = QAction('打开所在文件夹', self)
        open_folder_action.triggered.connect(self.open_folder)
        menu.addAction(open_folder_action)
        
        open_file_action = QAction('打开文件', self)
        open_file_action.triggered.connect(self.open_file)
        menu.addAction(open_file_action)
        
        menu.addSeparator()
        
        delete_recycle_action = QAction('删除至回收站', self)
        delete_recycle_action.triggered.connect(self.delete_to_recycle)
        menu.addAction(delete_recycle_action)
        
        delete_permanent_action = QAction('永久删除', self)
        delete_permanent_action.triggered.connect(self.delete_permanent)
        menu.addAction(delete_permanent_action)
        
        menu.exec_(self.result_table.viewport().mapToGlobal(position))

    def get_selected_files(self):
        selected_rows = set()
        for item in self.result_table.selectedItems():
            selected_rows.add(item.row())
        
        selected_files = []
        for row in selected_rows:
            path_item = self.result_table.item(row, 1)
            name_item = self.result_table.item(row, 0)
            
            if path_item is None or name_item is None:
                continue
            
            file_path = path_item.text()
            file_name = name_item.text()
            
            if file_path and file_name:
                selected_files.append({
                    'path': file_path,
                    'name': file_name
                })
        
        return selected_files

    def show_file_detail(self):
        selected_files = self.get_selected_files()
        if not selected_files:
            QMessageBox.warning(self, '提示', '请先选择一个文件')
            return
        
        if len(selected_files) > 1:
            QMessageBox.information(self, '提示', '请只选择一个文件查看详细信息')
            return
        
        file_info = selected_files[0]
        file_path = file_info['path']
        
        logger.info(f"尝试获取文件详细信息: {file_path}")
        
        if not file_path:
            QMessageBox.warning(self, '错误', '文件路径为空')
            return
        
        try:
            if os.path.exists(file_path):
                if not os.access(file_path, os.R_OK):
                    QMessageBox.warning(self, '权限错误', f'没有权限访问文件：\n{file_path}')
                    return
                
                stat = os.stat(file_path)
                file_size = stat.st_size
                file_size_str = self.format_size(file_size)
                file_date = datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
                file_created = datetime.fromtimestamp(stat.st_ctime).strftime('%Y-%m-%d %H:%M:%S')
                file_ext = os.path.splitext(file_info['name'])[1].lower()
                file_type = self.type_map.get(file_ext, '其它类')
                
                detail_text = "文件详细信息\n\n"
                detail_text += f"文件名：{file_info['name']}\n"
                detail_text += f"文件路径：{file_path}\n"
                detail_text += f"文件大小：{file_size_str} ({file_size:,} 字节)\n"
                detail_text += f"修改日期：{file_date}\n"
                detail_text += f"创建日期：{file_created}\n"
                detail_text += f"文件类型：{file_type}\n"
                detail_text += f"扩展名：{file_ext if file_ext else '无'}\n"
                
                msg_box = QMessageBox(self)
                msg_box.setWindowTitle('文件详细信息')
                msg_box.setText(detail_text)
                msg_box.setIcon(QMessageBox.Information)
                msg_box.setTextFormat(Qt.PlainText)
                msg_box.exec_()
                
                logger.info(f"成功获取文件详细信息: {file_path}")
            else:
                logger.warning(f"文件不存在: {file_path}")
                QMessageBox.warning(self, '警告', f'文件不存在，可能已被删除或移动：\n{file_path}')
        except PermissionError as e:
            logger.error(f"权限错误: {file_path} - {str(e)}")
            QMessageBox.warning(self, '权限错误', f'没有权限访问文件：\n{file_path}\n\n错误信息：{str(e)}')
        except FileNotFoundError as e:
            logger.error(f"文件未找到: {file_path} - {str(e)}")
            QMessageBox.warning(self, '文件未找到', f'文件不存在：\n{file_path}\n\n错误信息：{str(e)}')
        except OSError as e:
            logger.error(f"系统错误: {file_path} - {str(e)}")
            QMessageBox.warning(self, '系统错误', f'无法访问文件：\n{file_path}\n\n错误信息：{str(e)}')
        except Exception as e:
            logger.error(f"未知错误: {file_path} - {str(e)}")
            QMessageBox.warning(self, '错误', f'无法获取文件信息：\n{file_path}\n\n错误信息：{str(e)}')

    def delete_permanent(self):
        selected_files = self.get_selected_files()
        if not selected_files:
            return
            
        reply = QMessageBox.question(
            self, 
            '确认删除', 
            f'确定要永久删除选中的 {len(selected_files)} 个文件吗？\n此操作无法撤销！',
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            success_count = 0
            for file_info in selected_files:
                try:
                    if os.path.exists(file_info['path']):
                        os.remove(file_info['path'])
                        success_count += 1
                        self.log_text.append(f'已永久删除: {file_info["name"]}')
                except Exception as e:
                    self.log_text.append(f'删除失败: {file_info["name"]} - {str(e)}')
            
            QMessageBox.information(self, '完成', f'成功删除 {success_count}/{len(selected_files)} 个文件')
            self.refresh_results()

    def delete_to_recycle(self):
        selected_files = self.get_selected_files()
        if not selected_files:
            return
            
        reply = QMessageBox.question(
            self, 
            '确认删除', 
            f'确定要将选中的 {len(selected_files)} 个文件删除到回收站吗？',
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.status_label.setText('正在删除到回收站...')
            self.progress_bar.setVisible(True)
            self.progress_bar.setMaximum(len(selected_files))
            
            # 创建删除线程
            self.delete_thread = DeleteThread(selected_files)
            self.delete_thread.deleteProgress.connect(self.on_delete_progress)
            self.delete_thread.deleteFinished.connect(self.on_delete_finished)
            self.delete_thread.fileDeleted.connect(self.on_file_deleted)
            self.delete_thread.start()

    def on_delete_progress(self, current, total, message):
        self.progress_bar.setValue(current)
        self.log_text.append(message)
    
    def on_file_deleted(self, file_path):
        for row in range(self.result_table.rowCount()):
            item = self.result_table.item(row, 1)
            if item and item.text() == file_path:
                self.result_table.removeRow(row)
                break
        
    def on_delete_finished(self, success_count, total):
        self.progress_bar.setVisible(False)
        self.status_label.setText('就绪')
        QMessageBox.information(self, '完成', f'成功删除 {success_count}/{total} 个文件到回收站')
        self.update_file_type_stats_from_table()

    def move_files(self):
        selected_files = self.get_selected_files()
        dest_path = self.dest_input.text().strip()
        
        if not selected_files:
            QMessageBox.warning(self, '警告', '请先选择要移动的文件！')
            return
            
        if not dest_path:
            QMessageBox.warning(self, '警告', '请选择目标位置！')
            return
            
        if not os.path.exists(dest_path):
            QMessageBox.warning(self, '警告', '目标位置不存在！')
            return
        
        success_count = 0
        for file_info in selected_files:
            try:
                src_path = file_info['path']
                dest_file = os.path.join(dest_path, file_info['name'])
                
                if os.path.exists(dest_file):
                    reply = QMessageBox.question(
                        self, 
                        '文件已存在', 
                        f'文件 {file_info["name"]} 已存在，是否覆盖？',
                        QMessageBox.Yes | QMessageBox.No
                    )
                    if reply != QMessageBox.Yes:
                        continue
                
                shutil.move(src_path, dest_file)
                success_count += 1
                self.log_text.append(f'已移动: {file_info["name"]} 从 {os.path.dirname(src_path)} 到 {dest_path}')
            except Exception as e:
                self.log_text.append(f'移动失败: {file_info["name"]} - {str(e)}')
        
        QMessageBox.information(self, '完成', f'成功移动 {success_count}/{len(selected_files)} 个文件')
        self.refresh_results()

    def copy_files(self):
        selected_files = self.get_selected_files()
        dest_path = self.dest_input.text().strip()
        
        if not selected_files:
            QMessageBox.warning(self, '警告', '请先选择要复制的文件！')
            return
            
        if not dest_path:
            QMessageBox.warning(self, '警告', '请选择目标位置！')
            return
            
        if not os.path.exists(dest_path):
            QMessageBox.warning(self, '警告', '目标位置不存在！')
            return
        
        success_count = 0
        for file_info in selected_files:
            try:
                src_path = file_info['path']
                dest_file = os.path.join(dest_path, file_info['name'])
                
                if os.path.exists(dest_file):
                    reply = QMessageBox.question(
                        self, 
                        '文件已存在', 
                        f'文件 {file_info["name"]} 已存在，是否覆盖？',
                        QMessageBox.Yes | QMessageBox.No
                    )
                    if reply != QMessageBox.Yes:
                        continue
                
                shutil.copy2(src_path, dest_file)
                success_count += 1
                self.log_text.append(f'已复制: {file_info["name"]} 从 {os.path.dirname(src_path)} 到 {dest_path}')
            except Exception as e:
                self.log_text.append(f'复制失败: {file_info["name"]} - {str(e)}')
        
        QMessageBox.information(self, '完成', f'成功复制 {success_count}/{len(selected_files)} 个文件')

    def refresh_results(self):
        keyword = self.keyword_input.text().strip()
        if keyword:
            filtered_results = [r for r in self.search_results if keyword in r['name'].lower()]
            self.display_results(filtered_results)

    def open_file(self):
        selected_files = self.get_selected_files()
        if selected_files:
            file_path = selected_files[0]['path']
            try:
                if sys.platform == 'win32':
                    os.startfile(file_path)
                elif sys.platform == 'darwin':
                    subprocess.run(['open', file_path])
                else:
                    subprocess.run(['xdg-open', file_path])
            except Exception as e:
                QMessageBox.warning(self, '错误', f'无法打开文件: {str(e)}')

    def open_folder(self):
        selected_files = self.get_selected_files()
        if selected_files:
            file_path = selected_files[0]['path']
            file_path = os.path.abspath(file_path)
            folder_path = os.path.dirname(file_path)
            try:
                if sys.platform == 'win32':
                    if not os.path.exists(file_path):
                        QMessageBox.warning(self, '错误', f'文件不存在:\n{file_path}')
                        return
                    
                    if not os.path.exists(folder_path):
                        QMessageBox.warning(self, '错误', f'文件夹不存在:\n{folder_path}')
                        return
                    
                    subprocess.Popen(f'explorer /select,"{file_path}"', shell=True)
                elif sys.platform == 'darwin':
                    subprocess.run(['open', '-R', file_path])
                else:
                    subprocess.run(['xdg-open', folder_path])
            except Exception as e:
                QMessageBox.warning(self, '错误', f'无法打开文件夹: {str(e)}\n路径: {file_path}')

    def on_selection_changed(self):
        if self.preview_checkbox.isChecked():
            selected_files = self.get_selected_files()
            if selected_files:
                file_path = selected_files[0]['path']
                if file_path != self.current_preview_file:
                    self.current_preview_file = file_path
                    self.preview_file(show_warning=False)

    def toggle_auto_preview(self, state):
        if state == Qt.Checked:
            selected_files = self.get_selected_files()
            if selected_files:
                self.preview_file(show_warning=False)

    def preview_file(self, show_warning=True):
        selected_files = self.get_selected_files()
        if not selected_files:
            if show_warning:
                QMessageBox.warning(self, '警告', '请先选择要预览的文件！')
            return
        
        file_path = selected_files[0]['path']
        file_ext = os.path.splitext(file_path)[1].lower()
        
        if file_ext in self.image_extensions:
            self.preview_image(file_path)
        elif file_ext in self.text_extensions:
            self.preview_text_file(file_path)
        else:
            self.show_unsupported_preview(file_ext)

    def preview_image(self, file_path):
        try:
            pixmap = QPixmap(file_path)
            if pixmap.isNull():
                self.image_preview_label.setText("无法加载图像")
                self.image_preview_label.setPixmap(QPixmap())
            else:
                scaled_pixmap = pixmap.scaled(
                    self.image_preview_label.size(),
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation
                )
                self.image_preview_label.setPixmap(scaled_pixmap)
            
            self.image_preview_label.setVisible(True)
            self.preview_text.setVisible(False)
        except Exception as e:
            self.image_preview_label.setText(f"预览失败: {str(e)}")
            self.image_preview_label.setPixmap(QPixmap())
            self.image_preview_label.setVisible(True)
            self.preview_text.setVisible(False)

    def preview_text_file(self, file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
                if len(content) > 10000:
                    content = content[:10000] + '\n\n... (文件过大，仅显示前10000字符)'
                self.preview_text.setText(content)
                self.preview_text.setVisible(True)
                self.image_preview_label.setVisible(False)
        except UnicodeDecodeError:
            try:
                with open(file_path, 'r', encoding='gbk') as f:
                    content = f.read()
                    if len(content) > 10000:
                        content = content[:10000] + '\n\n... (文件过大，仅显示前10000字符)'
                    self.preview_text.setText(content)
                    self.preview_text.setVisible(True)
                    self.image_preview_label.setVisible(False)
            except Exception as e:
                self.preview_text.setText(f'无法预览此文件: {str(e)}')
                self.preview_text.setVisible(True)
                self.image_preview_label.setVisible(False)
        except Exception as e:
            self.preview_text.setText(f'无法预览此文件: {str(e)}')
            self.preview_text.setVisible(True)
            self.image_preview_label.setVisible(False)
            self.preview_checkbox.setChecked(True)

    def show_unsupported_preview(self, file_ext):
        supported_text = ', '.join(sorted(self.text_extensions))
        supported_image = ', '.join(sorted(self.image_extensions))
        message = f'此文件类型 ({file_ext}) 不支持预览。\n\n'
        message += f'支持的文本格式: {supported_text}\n'
        message += f'支持的图像格式: {supported_image}'
        
        self.preview_text.setText(message)
        self.preview_text.setVisible(True)
        self.image_preview_label.setVisible(False)
    
    def closeEvent(self, event):
        """窗口关闭时清理资源"""
        try:
            # 保存配置
            self.save_config()
            
            if hasattr(self, 'indexer') and self.indexer:
                self.indexer.close()
            
            if hasattr(self, 'search_history') and self.search_history:
                # 搜索历史会在保存配置时自动保存，无需额外清理
                pass
            
            if hasattr(self, 'search_thread') and self.search_thread:
                if self.search_thread.isRunning():
                    self.search_thread.stop()
                    self.search_thread.wait()
            
            if hasattr(self, 'delete_thread') and self.delete_thread:
                if self.delete_thread.isRunning():
                    self.delete_thread.stop()
                    self.delete_thread.wait()
            
            if hasattr(self, 'size_calculator_thread') and self.size_calculator_thread:
                if self.size_calculator_thread.isRunning():
                    self.size_calculator_thread.stop()
                    self.size_calculator_thread.wait()
        except Exception as e:
            logger.error(f"清理资源时出错: {e}")
        
        event.accept()


def main():
    app = QApplication(sys.argv)
    
    # Set application icon
    def get_resource_path(relative_path):
        try:
            base_path = sys._MEIPASS
        except Exception:
            base_path = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base_path, relative_path)
    
    icon_path = get_resource_path('image1.ico')
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    
    app.setStyle('Fusion')
    
    window = FileSearchTool()
    window.show()
    
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
