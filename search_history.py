"""
搜索历史记录模块
"""
import os
import json
from datetime import datetime
from typing import List, Dict, Optional
from pathlib import Path


class SearchHistory:
    """搜索历史管理器"""
    
    def __init__(self, history_file: str = None, max_history: int = 50):
        """初始化搜索历史"""
        if history_file is None:
            history_file = os.path.join(os.path.dirname(__file__), 'search_history.json')
        
        self.history_file = history_file
        self.max_history = max_history
        self.history: List[Dict] = []
        self._load_history()
    
    def _load_history(self):
        """加载搜索历史"""
        try:
            if os.path.exists(self.history_file):
                with open(self.history_file, 'r', encoding='utf-8') as f:
                    self.history = json.load(f)
        except Exception as e:
            print(f"加载搜索历史失败: {e}")
            self.history = []
    
    def _save_history(self):
        """保存搜索历史"""
        try:
            with open(self.history_file, 'w', encoding='utf-8') as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"保存搜索历史失败: {e}")
    
    def add_search(self, keyword: str, search_path: str, result_count: int,
                   search_options: Optional[Dict] = None):
        """添加搜索记录"""
        record = {
            'keyword': keyword,
            'search_path': search_path,
            'result_count': result_count,
            'timestamp': datetime.now().isoformat(),
            'search_options': search_options or {}
        }
        
        # 移除重复的关键词搜索
        self.history = [h for h in self.history if not (
            h['keyword'] == keyword and h['search_path'] == search_path
        )]
        
        # 添加到开头
        self.history.insert(0, record)
        
        # 限制历史记录数量
        if len(self.history) > self.max_history:
            self.history = self.history[:self.max_history]
        
        self._save_history()
    
    def get_recent_keywords(self, limit: int = 10) -> List[str]:
        """获取最近搜索的关键词"""
        keywords = [h['keyword'] for h in self.history if h['keyword']]
        # 去重并保持顺序
        seen = set()
        unique_keywords = []
        for keyword in keywords:
            if keyword not in seen:
                seen.add(keyword)
                unique_keywords.append(keyword)
                if len(unique_keywords) >= limit:
                    break
        return unique_keywords
    
    def get_recent_paths(self, limit: int = 10) -> List[str]:
        """获取最近搜索的路径"""
        paths = [h['search_path'] for h in self.history if h['search_path']]
        # 去重并保持顺序
        seen = set()
        unique_paths = []
        for path in paths:
            if path not in seen:
                seen.add(path)
                unique_paths.append(path)
                if len(unique_paths) >= limit:
                    break
        return unique_paths
    
    def get_history(self, limit: Optional[int] = None) -> List[Dict]:
        """获取搜索历史"""
        if limit:
            return self.history[:limit]
        return self.history
    
    def clear_history(self):
        """清空搜索历史"""
        self.history = []
        self._save_history()
    
    def search_history(self, keyword: str) -> List[Dict]:
        """在历史记录中搜索"""
        keyword_lower = keyword.lower()
        return [h for h in self.history 
                if keyword_lower in h['keyword'].lower() 
                or keyword_lower in h['search_path'].lower()]