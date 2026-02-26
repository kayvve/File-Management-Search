"""
文件索引数据库模块
使用 SQLite 实现文件索引，大幅提升搜索速度
"""
import os
import sqlite3
import json
import re
import logging
from datetime import datetime
from typing import List, Dict, Optional, Tuple, Iterator
from pathlib import Path
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)


@dataclass
class FileIndexEntry:
    """文件索引条目"""
    path: str
    name: str
    size: int
    mtime: float
    ext: str
    file_type: str
    indexed_at: float


class FileIndexer:
    """文件索引器"""
    
    def __init__(self, db_path: str = None):
        """初始化索引器"""
        if db_path is None:
            db_path = os.path.join(os.path.dirname(__file__), 'file_index.db')
        
        self.db_path = db_path
        self.conn = None
        self._init_db()
    
    def _init_db(self):
        """初始化数据库"""
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=NORMAL')
        self.conn.execute('PRAGMA cache_size=-64000')  # 64MB cache
        
        # 注册 REGEXP 函数
        def regexp(expr, item):
            try:
                return re.search(expr, item) is not None
            except re.error:
                return False
        
        self.conn.create_function("REGEXP", 2, regexp)
        
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS file_index (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime REAL NOT NULL,
                ext TEXT NOT NULL,
                file_type TEXT NOT NULL,
                indexed_at REAL NOT NULL
            )
        ''')
        
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS index_metadata (
                root_path TEXT PRIMARY KEY,
                indexed_at REAL NOT NULL,
                file_count INTEGER NOT NULL,
                total_size INTEGER NOT NULL
            )
        ''')
        
        # 创建索引
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_name ON file_index(name)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_ext ON file_index(ext)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_file_type ON file_index(file_type)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_mtime ON file_index(mtime)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_size ON file_index(size)')
        
        # 添加复合索引以优化常见查询
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_name_ext ON file_index(name, ext)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_type_size ON file_index(file_type, size)')
        
        self.conn.commit()
    
    def add_file(self, entry: FileIndexEntry):
        """添加或更新文件索引"""
        try:
            self.conn.execute('''
                INSERT OR REPLACE INTO file_index 
                (path, name, size, mtime, ext, file_type, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (entry.path, entry.name, entry.size, entry.mtime, 
                  entry.ext, entry.file_type, entry.indexed_at))
        except sqlite3.Error:
            pass
    
    def add_files_batch(self, entries: List[FileIndexEntry]):
        """批量添加文件索引"""
        try:
            self.conn.execute('BEGIN TRANSACTION')
            data = [(e.path, e.name, e.size, e.mtime, e.ext, 
                    e.file_type, e.indexed_at) for e in entries]
            self.conn.executemany('''
                INSERT OR REPLACE INTO file_index 
                (path, name, size, mtime, ext, file_type, indexed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', data)
            self.conn.commit()
        except sqlite3.Error as e:
            self.conn.rollback()
            logger.error(f"批量索引错误: {e}")
    
    def search_by_name(self, keyword: str, case_sensitive: bool = False,
                       whole_word: bool = False, use_regex: bool = False,
                       limit: Optional[int] = None) -> List[Dict]:
        """按文件名搜索"""
        query = 'SELECT * FROM file_index WHERE 1=1'
        params = []
        
        if use_regex:
            query += ' AND name REGEXP ?'
            params.append(keyword)
        else:
            if whole_word:
                # 全字匹配
                if case_sensitive:
                    query += ' AND name = ?'
                    params.append(keyword)
                else:
                    query += ' AND LOWER(name) = LOWER(?)'
                    params.append(keyword)
            else:
                # 包含匹配
                if case_sensitive:
                    query += ' AND name LIKE ?'
                    params.append(f'%{keyword}%')
                else:
                    query += ' AND LOWER(name) LIKE LOWER(?)'
                    params.append(f'%{keyword}%')
        
        if limit:
            query += f' LIMIT {limit}'
        
        try:
            cursor = self.conn.execute(query, params)
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"搜索错误: {e}")
            return []
    
    def search_by_size(self, min_size: Optional[int] = None,
                       max_size: Optional[int] = None,
                       limit: Optional[int] = None) -> List[Dict]:
        """按文件大小搜索"""
        query = 'SELECT * FROM file_index WHERE 1=1'
        params = []
        
        if min_size is not None:
            query += ' AND size >= ?'
            params.append(min_size)
        
        if max_size is not None:
            query += ' AND size <= ?'
            params.append(max_size)
        
        if limit:
            query += f' LIMIT {limit}'
        
        try:
            cursor = self.conn.execute(query, params)
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"搜索错误: {e}")
            return []
    
    def search_by_date(self, date_start: Optional[str] = None,
                       date_end: Optional[str] = None,
                       limit: Optional[int] = None) -> List[Dict]:
        """按修改日期搜索"""
        query = 'SELECT * FROM file_index WHERE 1=1'
        params = []
        
        if date_start:
            try:
                start_timestamp = datetime.strptime(date_start, '%Y-%m-%d').timestamp()
                query += ' AND mtime >= ?'
                params.append(start_timestamp)
            except ValueError:
                pass
        
        if date_end:
            try:
                end_timestamp = datetime.strptime(date_end, '%Y-%m-%d').timestamp()
                query += ' AND mtime <= ?'
                params.append(end_timestamp)
            except ValueError:
                pass
        
        if limit:
            query += f' LIMIT {limit}'
        
        try:
            cursor = self.conn.execute(query, params)
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"搜索错误: {e}")
            return []
    
    def search_by_extension(self, extensions: List[str],
                           limit: Optional[int] = None) -> List[Dict]:
        """按扩展名搜索"""
        query = 'SELECT * FROM file_index WHERE ext IN ({})'.format(
            ','.join(['?' for _ in extensions])
        )
        params = [ext.lower() for ext in extensions]
        
        if limit:
            query += f' LIMIT {limit}'
        
        try:
            cursor = self.conn.execute(query, params)
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"搜索错误: {e}")
            return []
    
    def advanced_search(self, keyword: Optional[str] = None,
                        case_sensitive: bool = False,
                        whole_word: bool = False,
                        use_regex: bool = False,
                        min_size: Optional[int] = None,
                        max_size: Optional[int] = None,
                        date_start: Optional[str] = None,
                        date_end: Optional[str] = None,
                        extensions: Optional[List[str]] = None,
                        file_types: Optional[List[str]] = None,
                        limit: Optional[int] = None) -> List[Dict]:
        """高级搜索"""
        query = 'SELECT * FROM file_index WHERE 1=1'
        params = []
        
        # 文件名过滤
        if keyword:
            if use_regex:
                query += ' AND name REGEXP ?'
                params.append(keyword)
            else:
                if whole_word:
                    if case_sensitive:
                        query += ' AND name = ?'
                        params.append(keyword)
                    else:
                        query += ' AND LOWER(name) = LOWER(?)'
                        params.append(keyword)
                else:
                    if case_sensitive:
                        query += ' AND name LIKE ?'
                        params.append(f'%{keyword}%')
                    else:
                        query += ' AND LOWER(name) LIKE LOWER(?)'
                        params.append(f'%{keyword}%')
        
        # 大小过滤
        if min_size is not None:
            query += ' AND size >= ?'
            params.append(min_size)
        
        if max_size is not None:
            query += ' AND size <= ?'
            params.append(max_size)
        
        # 日期过滤
        if date_start:
            try:
                start_timestamp = datetime.strptime(date_start, '%Y-%m-%d').timestamp()
                query += ' AND mtime >= ?'
                params.append(start_timestamp)
            except ValueError:
                pass
        
        if date_end:
            try:
                end_timestamp = datetime.strptime(date_end, '%Y-%m-%d').timestamp()
                query += ' AND mtime <= ?'
                params.append(end_timestamp)
            except ValueError:
                pass
        
        # 扩展名过滤
        if extensions:
            placeholders = ','.join(['?' for _ in extensions])
            query += f' AND ext IN ({placeholders})'
            params.extend([ext.lower() for ext in extensions])
        
        # 文件类型过滤
        if file_types:
            placeholders = ','.join(['?' for _ in file_types])
            query += f' AND file_type IN ({placeholders})'
            params.extend(file_types)
        
        if limit:
            query += f' LIMIT {limit}'
        
        try:
            cursor = self.conn.execute(query, params)
            return [self._row_to_dict(row) for row in cursor.fetchall()]
        except sqlite3.Error as e:
            logger.error(f"搜索错误: {e}")
            return []
    
    def get_file_count(self) -> int:
        """获取索引文件总数"""
        try:
            cursor = self.conn.execute('SELECT COUNT(*) FROM file_index')
            return cursor.fetchone()[0]
        except sqlite3.Error:
            return 0
    
    def remove_files_under_path(self, path: str):
        """移除指定路径下的所有文件索引"""
        try:
            self.conn.execute('DELETE FROM file_index WHERE path LIKE ?', 
                           (f'{path}\\%',))
            self.conn.execute('DELETE FROM file_index WHERE path LIKE ?', 
                           (f'{path}/%',))
            self.conn.commit()
        except sqlite3.Error as e:
            logger.error(f"删除索引错误: {e}")
    
    def clear_index(self):
        """清空所有索引"""
        try:
            self.conn.execute('DELETE FROM file_index')
            self.conn.execute('DELETE FROM index_metadata')
            self.conn.commit()
        except sqlite3.Error as e:
            logger.error(f"清空索引错误: {e}")
    
    def vacuum(self):
        """优化数据库"""
        try:
            self.conn.execute('VACUUM')
            self.conn.commit()
        except sqlite3.Error as e:
            logger.error(f"优化数据库错误: {e}")
    
    def _row_to_dict(self, row) -> Dict:
        """将数据库行转换为字典"""
        return {
            'id': row[0],
            'path': row[1],
            'name': row[2],
            'size': row[3],
            'mtime': row[4],
            'ext': row[5],
            'file_type': row[6],
            'indexed_at': row[7]
        }
    
    def close(self):
        """关闭数据库连接"""
        if self.conn:
            self.conn.close()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
