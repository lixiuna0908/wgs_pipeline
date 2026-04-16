import os
import time
import functools
import threading
from pathlib import Path
from enum import Enum

import polars as pl
import pysam
from diskcache import Cache

class Status(Enum):
    PENDING = "PENDING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"

class BioDataHub:
    BASE_PATH = "/mnt/oss/databases/"
    CACHE_DIR = "/tmp/bio_cache"

    def __init__(self):
        # 确保缓存目录存在
        os.makedirs(self.CACHE_DIR, exist_ok=True)
        # 初始化 diskcache
        self.cache = Cache(self.CACHE_DIR)
        
        # 建立文件路径
        self.genemap2_path = os.path.join(self.BASE_PATH, "txt", "genemap2.txt")
        self.mim2gene_path = os.path.join(self.BASE_PATH, "txt", "mim2gene.txt")
        self.clinvar_vcf_path = os.path.join(self.BASE_PATH, "vcf", "clinvar", "clinvar.vcf.gz")
        
        # 线程锁，用于保护共享资源（如 pysam VariantFile）
        self._lock = threading.Lock()
        self._clinvar_vcf = None
        
        # Polars LazyFrames 初始化
        self._init_lazy_frames()

    def _init_lazy_frames(self):
        """初始化 Polars LazyFrames"""
        # genemap2.txt 前 3 行是注释，第 4 行是表头
        self.lf_genemap2 = pl.scan_csv(
            self.genemap2_path,
            separator="\t",
            has_header=True,
            skip_rows=3,  # 跳过前三行注释，让第4行作为表头
            infer_schema_length=1000,
            ignore_errors=True
        )
        
        # mim2gene.txt 前 4 行是注释，第 5 行是表头
        self.lf_mim2gene = pl.scan_csv(
            self.mim2gene_path,
            separator="\t",
            has_header=True,
            skip_rows=4,  # 跳过前四行注释
            infer_schema_length=1000,
            ignore_errors=True
        )

    def _get_clinvar_vcf(self):
        """懒加载 clinvar VCF 文件"""
        if self._clinvar_vcf is None:
            with self._lock:
                if self._clinvar_vcf is None:
                    # 检查索引文件是否存在
                    tbi_path = self.clinvar_vcf_path + ".tbi"
                    if not os.path.exists(tbi_path):
                        raise FileNotFoundError(
                            f"ClinVar VCF 索引文件缺失: {tbi_path}。\n"
                            f"请使用 tabix 补齐: tabix -p vcf {self.clinvar_vcf_path}"
                        )
                    self._clinvar_vcf = pysam.VariantFile(self.clinvar_vcf_path)
        return self._clinvar_vcf

    def _retry_on_network_error(retries=3, delay=1):
        """处理网络超时/OSError的重试装饰器"""
        def decorator(func):
            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                for attempt in range(retries):
                    try:
                        return func(*args, **kwargs)
                    except OSError as e:
                        if attempt == retries - 1:
                            print(f"[{threading.current_thread().name}] 请求失败，已重试 {retries} 次: {e}")
                            return Status.PENDING
                        time.sleep(delay)
            return wrapper
        return decorator

    def _cache_result(expire=86400):
        """使用 diskcache 进行本地缓存的装饰器 (默认 24 小时)"""
        def decorator(func):
            @functools.wraps(func)
            def wrapper(self, *args, **kwargs):
                # 构造缓存 key：类名:方法名:参数
                key = f"{self.__class__.__name__}:{func.__name__}:{args}:{kwargs}"
                result = self.cache.get(key)
                if result is not None:
                    return result
                
                result = func(self, *args, **kwargs)
                
                # 如果结果不是 PENDING，则存入缓存
                if result is not Status.PENDING:
                    self.cache.set(key, result, expire=expire)
                return result
            return wrapper
        return decorator

    @_retry_on_network_error(retries=3)
    @_cache_result(expire=86400)
    def query_gene_phenotype(self, symbol: str):
        """
        通过基因名快速获取疾病和遗传方式
        使用 collect() 前置 Filter
        """
        try:
            # 过滤并收集结果
            result = (
                self.lf_genemap2
                .filter(pl.col("Approved Gene Symbol") == symbol)
                .select(["Approved Gene Symbol", "Phenotypes"])
                .collect()
            )
            
            if len(result) == 0:
                return None
                
            # 返回字典列表
            return result.to_dicts()
        except Exception as e:
            raise OSError(f"Polars 查询失败: {e}")

    @_retry_on_network_error(retries=3)
    @_cache_result(expire=86400)
    def fetch_clinvar_variant(self, chrom: str, pos: int, ref: str, alt: str):
        """
        利用 pysam 随机访问 ClinVar VCF 获取位点信息
        """
        vcf = self._get_clinvar_vcf()
        
        # ClinVar 的 CHROM 列通常没有 "chr" 前缀，如果传入的有，我们去掉它
        chrom = chrom.replace("chr", "")
        
        try:
            with self._lock: # 保护 pysam 迭代器
                # pysam fetch 是 0-based, half-open，但提供字符串区域时是 1-based
                # fetch(chrom, start, end)
                records = vcf.fetch(chrom, pos - 1, pos)
                
                for record in records:
                    if record.pos == pos and record.ref == ref and alt in [a for a in record.alts]:
                        # 找到匹配的位点
                        return {
                            "chrom": chrom,
                            "pos": pos,
                            "id": record.id,
                            "ref": ref,
                            "alt": alt,
                            "clnsig": record.info.get("CLNSIG", ["Unknown"])[0],
                            "clndn": record.info.get("CLNDN", ["Unknown"])[0]
                        }
            return None
        except ValueError as e:
            # pysam 可能会抛出 ValueError 如果区域无效
            raise OSError(f"Pysam fetch 失败: {e}")

    def close(self):
        """清理资源"""
        if self._clinvar_vcf:
            self._clinvar_vcf.close()
        self.cache.close()

# ----------------- 冒烟测试脚本 (Smoke Test) -----------------
def run_smoke_test():
    print("初始化 BioDataHub...")
    hub = BioDataHub()
    
    # 测试参数
    test_gene = "ALDH1A1"
    test_variant = {"chrom": "1", "pos": 66926, "ref": "AG", "alt": "A"}  # 从前面探查的 clinvar.vcf.gz 取的一个位点
    
    print(f"\n--- 1. 测试基因查询 (query_gene_phenotype) ---")
    print(f"查询基因: {test_gene}")
    
    # 首次查询 (拉取 OSS)
    start_time = time.time()
    res1 = hub.query_gene_phenotype(test_gene)
    t1 = time.time() - start_time
    print(f"[首次查询] 耗时: {t1:.4f} 秒, 结果: {res1}")
    
    # 二次查询 (命中缓存)
    start_time = time.time()
    res2 = hub.query_gene_phenotype(test_gene)
    t2 = time.time() - start_time
    print(f"[二次查询] 耗时: {t2:.4f} 秒, 结果: {res2}")
    
    print(f"\n--- 2. 测试变异查询 (fetch_clinvar_variant) ---")
    print(f"查询位点: {test_variant}")
    
    # 首次查询 (拉取 OSS)
    start_time = time.time()
    res3 = hub.fetch_clinvar_variant(**test_variant)
    t3 = time.time() - start_time
    print(f"[首次查询] 耗时: {t3:.4f} 秒, 结果: {res3}")
    
    # 二次查询 (命中缓存)
    start_time = time.time()
    res4 = hub.fetch_clinvar_variant(**test_variant)
    t4 = time.time() - start_time
    print(f"[二次查询] 耗时: {t4:.4f} 秒, 结果: {res4}")
    
    hub.close()
    print("\n冒烟测试完成。")

if __name__ == "__main__":
    run_smoke_test()
