import argparse
import subprocess
import logging
import time
import os
from pathlib import Path
import polars as pl
from cyvcf2 import VCF
import jinja2

# --- 配置日志 ---
def setup_logger(user_id):
    logger = logging.getLogger(__name__)
    logger.setLevel(logging.INFO)
    
    # 避免重复添加 handler
    if not logger.handlers:
        formatter = logging.Formatter('%(asctime)s [%(levelname)s] %(message)s')
        
        # 控制台输出
        ch = logging.StreamHandler()
        ch.setFormatter(formatter)
        logger.addHandler(ch)
        
        # 文件输出
        log_file = f"/mnt/oss/reports/{user_id}/pipeline_{user_id}.log"
        # 确保目录存在
        os.makedirs(f"/mnt/oss/reports/{user_id}", exist_ok=True)
        fh = logging.FileHandler(log_file)
        fh.setFormatter(formatter)
        logger.addHandler(fh)
        
    return logger

# 全局 logger 占位，在 main 中初始化
logger = logging.getLogger(__name__)

# --- 全局路径配置 ---

REF_GENOME = "/mnt/oss/databases/GRCh38.fa"
CLINVAR_VCF = "/mnt/oss/databases/vcf/clinvar/clinvar.vcf.gz"
DBSNP_VCF = "/mnt/oss/databases/vcf/dbSNP/dbsnp_hg38.vcf.gz"
GNOMAD_VCF = "/mnt/oss/databases/vcf/genomad/gnomad.exomes.r2.1.1.sites.vcf.bgz"
OMIM_TXT = "/mnt/oss/databases/txt/genemap2.txt"
CTD_PARQUET = "/mnt/oss/databases/CTD/human_gene_disease.parquet"

COSMIC_TSV = "/mnt/oss/databases/tsv/cosmic/Cosmic_CancerGeneCensus_v103_GRCh38.tsv"
GWAS_TSV = "/mnt/oss/databases/tsv/gwas/gwas-catalog-download-associations-alt-full.tsv"
PHARMGKB_TSV = "/mnt/oss/databases/tsv/clinical/clinical_annotations.tsv"

HPO_JSON = "/mnt/oss/databases/json/hp-full.json"



def run_cmd(cmd, desc):
    """执行 Shell 命令并记录日志"""
    logger.info(f"开始执行: {desc}")
    logger.debug(f"命令: {cmd}")
    start_time = time.time()
    
    try:
        # 确保使用 conda 环境的环境变量
        env = os.environ.copy()
        env["PATH"] = f"/root/miniconda3/envs/wgs_pipeline/bin:{env.get('PATH', '')}"
        
        subprocess.run(cmd, shell=True, check=True, executable='/bin/bash', env=env)
        elapsed = time.time() - start_time
        logger.info(f"完成: {desc} (耗时: {elapsed:.2f}s)")
    except subprocess.CalledProcessError as e:
        logger.error(f"执行失败: {desc}")
        logger.error(f"错误信息: {e}")
        raise

# --- 阶段一：基础流 (Base Pipeline) ---

def run_bwa_mem2(ref, fq1, fq2, out_dir, prefix):
    """运行 bwa 进行比对，并用 samtools 排序"""
    bam_out = out_dir / f"{prefix}_sorted.bam"
    
    if bam_out.exists():
        logger.info(f"跳过 BWA 比对，BAM文件已存在: {bam_out}")
        return bam_out
        
    # 管道操作：bwa mem -> samtools view (转BAM) -> samtools sort
    # 添加 -m 2G 限制每个线程内存使用，避免 OOM
    cmd = f"bwa mem -t 2 {ref} {fq1} {fq2} | samtools view -Sb - | samtools sort -@ 1 -m 2G -o {bam_out} -"
    run_cmd(cmd, "BWA-MEM Alignment & Samtools Sort")
    
    # 建库索引
    cmd_index = f"samtools index {bam_out}"
    run_cmd(cmd_index, "Samtools Index")
    
    return bam_out

def run_variant_calling(ref, bam, out_dir, prefix):
    """运行 bcftools 进行简易变异提取"""
    vcf_out = out_dir / f"{prefix}_raw.vcf.gz"
    
    if vcf_out.exists():
         logger.info(f"跳过 Bcftools Calling，VCF文件已存在: {vcf_out}")
         return vcf_out
         
    # bcftools mpileup -> bcftools call
    cmd = f"bcftools mpileup -Ou -f {ref} {bam} | bcftools call -mv -Oz -o {vcf_out}"
    run_cmd(cmd, "Bcftools Variant Calling")
    
    # 建库索引
    cmd_index = f"bcftools index -t {vcf_out}"
    run_cmd(cmd_index, "Bcftools Index")
    
    return vcf_out

# --- 阶段二：注释流 (Annotation Pipeline) ---

def annotate_vcf(vcf_in, out_dir, prefix):
    """使用 bcftools annotate 注释 VCF (包含 dbSNP, ClinVar, gnomAD)"""
    anno_vcf = out_dir / f"{prefix}_annotated.vcf.gz"
    
    if anno_vcf.exists():
        logger.info(f"跳过 Bcftools Annotation，文件已存在: {anno_vcf}")
        return anno_vcf
        
    # 步骤 0: 统一染色体命名格式 (chr1 -> 1)
    tmp_vcf0 = out_dir / f"{prefix}_tmp0.vcf.gz"
    cmd_rename = f"bcftools annotate --rename-chrs /root/rename_chrs.txt -Oz -o {tmp_vcf0} {vcf_in}"
    run_cmd(cmd_rename, "Bcftools Rename Chromosomes")
    run_cmd(f"bcftools index -t {tmp_vcf0}", "Bcftools Index (tmp0)")

    # 步骤 1: 使用 dbSNP 注释 rsID
    tmp_vcf1 = out_dir / f"{prefix}_tmp1.vcf.gz"
    cmd_dbsnp = f"bcftools annotate -a {DBSNP_VCF} -c ID -Oz -o {tmp_vcf1} {tmp_vcf0}"
    run_cmd(cmd_dbsnp, "Bcftools Annotation (dbSNP)")
    run_cmd(f"bcftools index -t {tmp_vcf1}", "Bcftools Index (tmp1)")

    # 步骤 2: 使用 ClinVar 注释临床意义
    tmp_vcf2 = out_dir / f"{prefix}_tmp2.vcf.gz"
    columns_clinvar = "INFO/CLNSIG,INFO/GENEINFO"
    cmd_clinvar = f"bcftools annotate -a {CLINVAR_VCF} -c {columns_clinvar} -Oz -o {tmp_vcf2} {tmp_vcf1}"
    run_cmd(cmd_clinvar, "Bcftools Annotation (ClinVar)")
    run_cmd(f"bcftools index -t {tmp_vcf2}", "Bcftools Index (tmp2)")

    # 步骤 3: 使用 gnomAD 注释人群频率 (特别是东亚人群 AF_eas 和总频率 AF)
    # gnomAD v2.1.1 INFO 字段中包含 AF (Total Allele Frequency) 和 AF_eas (East Asian Allele Frequency)
    columns_gnomad = "INFO/AF,INFO/AF_eas"
    cmd_gnomad = f"bcftools annotate -a {GNOMAD_VCF} -c {columns_gnomad} -Oz -o {anno_vcf} {tmp_vcf2}"
    run_cmd(cmd_gnomad, "Bcftools Annotation (gnomAD)")
    
    # 建库索引
    cmd_index = f"bcftools index -t {anno_vcf}"
    run_cmd(cmd_index, "Bcftools Index (Annotated VCF)")
    
    # 清理临时文件
    try:
        tmp_vcf0.unlink()
        Path(str(tmp_vcf0) + ".tbi").unlink()
        tmp_vcf1.unlink()
        Path(str(tmp_vcf1) + ".tbi").unlink()
        tmp_vcf2.unlink()
        Path(str(tmp_vcf2) + ".tbi").unlink()
    except Exception as e:
        logger.warning(f"清理临时文件失败: {e}")
    
    return anno_vcf

# --- 阶段三：智能流 (Intelligence Pipeline) ---

def parse_vcf_to_polars(vcf_file):
    """使用 cyvcf2 解析 VCF，并转换为 Polars DataFrame"""
    logger.info(f"解析 VCF 文件: {vcf_file}")
    vcf = VCF(str(vcf_file))
    
    def get_first_valid(val):
        if isinstance(val, tuple):
            for v in val:
                if v is not None:
                    return v
            return 0.0
        return val if val is not None else 0.0
        
    records = []
    y_chrom_count = 0
    for variant in vcf:
        # 提取基本信息
        chrom = variant.CHROM
        if chrom == 'Y' or chrom == 'chrY':
            y_chrom_count += 1
        pos = variant.POS
        ref = variant.REF
        alt = ",".join(variant.ALT)
        vid = variant.ID
        
        # 提取 INFO 字段中的注释信息 (依赖于前一步的 bcftools annotate)
        clnsig = variant.INFO.get('CLNSIG', 'Unknown')
        geneinfo = variant.INFO.get('GENEINFO', '')
        
        # 提取 gnomAD 人群频率 (如果不存在，默认为 0.0)
        af_raw = variant.INFO.get('AF', 0.0)
        af_eas_raw = variant.INFO.get('AF_eas', 0.0)
        
        # 处理多等位基因导致的 tuple 返回值
        af = get_first_valid(af_raw)
        af_eas = get_first_valid(af_eas_raw)
        
        # 简单解析 GENEINFO (格式通常是 GeneSymbol:GeneID)
        gene_symbol = ""
        if geneinfo:
            parts = str(geneinfo).split(':')
            if len(parts) > 0:
                gene_symbol = parts[0].split('|')[0] # 处理可能有多个基因的情况
                
        records.append({
            "CHROM": chrom,
            "POS": pos,
            "REF": ref,
            "ALT": alt,
            "ID": vid,
            "GeneSymbol": gene_symbol,
            "ClinVar_Significance": str(clnsig),
            "AF": float(af) if af is not None else 0.0,
            "AF_eas": float(af_eas) if af_eas is not None else 0.0
        })
    
    df = pl.DataFrame(records)
    
    # 简单的性别判断逻辑：如果有超过 100 个 Y 染色体变异，则认为是男性
    gender = "male" if y_chrom_count > 100 else "female"
    logger.info(f"成功解析 {len(df)} 条变异记录, Y 染色体变异数: {y_chrom_count}, 推断性别: {gender}")
    return df, gender

def load_knowledge_bases():
    """加载所有知识库到 Polars DataFrame"""
    logger.info("加载知识库...")
    
    # 1. OMIM
    try:
        import os
        if os.path.exists(OMIM_TXT):
            with open(OMIM_TXT, 'r') as f:
                for line in f:
                    if line.startswith("# Chromosome"):
                        headers = line.strip().strip("# ").split('\t')
                        break
            omim_df = pl.read_csv(OMIM_TXT, separator='\t', comment_prefix='#', has_header=False, infer_schema_length=10000, ignore_errors=True)
            omim_df.columns = headers
            omim_df = omim_df.select([
                pl.col("Approved Gene Symbol").alias("GeneSymbol"),
                pl.col("Phenotypes").alias("OMIM_Phenotypes"),
                pl.col("MIM Number").alias("OMIM_MIM_Number")
            ]).drop_nulls(subset=["GeneSymbol"])
            logger.info(f"加载 OMIM 成功，共 {len(omim_df)} 条记录")
        else:
            logger.warning("OMIM 文件不存在")
            omim_df = pl.DataFrame()
    except Exception as e:
        logger.warning(f"加载 OMIM 失败: {e}")
        omim_df = pl.DataFrame()

    # 2. CTD
    try:
        ctd_df = pl.read_parquet(CTD_PARQUET)
        ctd_df = ctd_df.select([
            pl.col("c0").alias("GeneSymbol"),
            pl.col("c2").alias("CTD_DiseaseName"),
            pl.col("c3").alias("CTD_DiseaseID")
        ])
        ctd_df = ctd_df.group_by("GeneSymbol").agg([
            pl.col("CTD_DiseaseName").unique().alias("CTD_DiseaseNames")
        ])
        logger.info(f"加载 CTD 成功，共 {len(ctd_df)} 条记录")
    except Exception as e:
        logger.warning(f"加载 CTD 失败: {e}")
        ctd_df = pl.DataFrame()

    # 3. COSMIC
    try:
        cosmic_df = pl.read_csv(COSMIC_TSV, separator='	', infer_schema_length=10000, ignore_errors=True)
        cosmic_df = cosmic_df.select([pl.col("GENE_SYMBOL").alias("GeneSymbol"), pl.col("TUMOUR_TYPES_SOMATIC"), pl.col("ROLE_IN_CANCER")])
        logger.info(f"加载 COSMIC 成功，共 {len(cosmic_df)} 条记录")
    except Exception as e:
        logger.warning(f"加载 COSMIC 失败: {e}")
        cosmic_df = pl.DataFrame()

    # 4. GWAS
    try:
        gwas_df = pl.read_csv(GWAS_TSV, separator='	', infer_schema_length=10000, ignore_errors=True, quote_char=None)
        gwas_df = gwas_df.select([pl.col("SNPS").alias("dbSNP_RS"), pl.col("DISEASE/TRAIT").alias("GWAS_Trait")])
        # 去重，因为一个 rsID 可能对应多个 trait
        gwas_df = gwas_df.group_by("dbSNP_RS").agg(pl.col("GWAS_Trait").unique().alias("GWAS_Traits"))
        logger.info(f"加载 GWAS 成功，共 {len(gwas_df)} 条记录")
    except Exception as e:
        logger.warning(f"加载 GWAS 失败: {e}")
        gwas_df = pl.DataFrame()

    # 5. PharmGKB
    try:
        pharm_df = pl.read_csv(PHARMGKB_TSV, separator='	', infer_schema_length=10000, ignore_errors=True)
        pharm_df = pharm_df.select([pl.col("Variant/Haplotypes").alias("dbSNP_RS"), pl.col("Drug(s)").alias("PharmGKB_Drugs"), pl.col("Phenotype(s)").alias("PharmGKB_Phenotypes")])
        pharm_df = pharm_df.group_by("dbSNP_RS").agg([pl.col("PharmGKB_Drugs").unique(), pl.col("PharmGKB_Phenotypes").unique()])
        logger.info(f"加载 PharmGKB 成功，共 {len(pharm_df)} 条记录")
    except Exception as e:
        logger.warning(f"加载 PharmGKB 失败: {e}")
        pharm_df = pl.DataFrame()

        # 6. HPO (仅做示例加载，实际需要解析图结构)
    try:
        import json
        with open(HPO_JSON, 'r') as f:
            hpo_data = json.load(f)
        logger.info(f"加载 HPO 成功")
    except Exception as e:
        logger.warning(f"加载 HPO 失败: {e}")
        hpo_data = {}

    return omim_df, ctd_df, cosmic_df, gwas_df, pharm_df, hpo_data



def generate_json_report(df_variants, omim_df, ctd_df, cosmic_df, gwas_df, pharm_df, hpo_data, out_file, user_id, gender):
    """关联知识库并生成 JSON 报告"""
    logger.info("开始关联知识库并生成报告...")
    import json
    
    # 1. 关联 OMIM 数据 (基于 GeneSymbol)
    if not omim_df.is_empty() and "GeneSymbol" in omim_df.columns:
        # omim_df 已经在 load_knowledge_bases 中处理好了列名
        df_variants = df_variants.join(omim_df, on="GeneSymbol", how="left")
        
    # 2. 关联 CTD 数据 (基于 GeneSymbol)
    if not ctd_df.is_empty() and "GeneSymbol" in ctd_df.columns:
        df_variants = df_variants.join(ctd_df, on="GeneSymbol", how="left")

    # 3. 关联 COSMIC 数据 (基于 GeneSymbol)
    if not cosmic_df.is_empty() and "GeneSymbol" in cosmic_df.columns:
        df_variants = df_variants.join(cosmic_df, on="GeneSymbol", how="left")

    # 4. 关联 GWAS 数据 (基于 ID)
    if not gwas_df.is_empty() and "dbSNP_RS" in gwas_df.columns:
        df_variants = df_variants.join(gwas_df, left_on="ID", right_on="dbSNP_RS", how="left")

    # 5. 关联 PharmGKB 数据 (基于 ID)
    if not pharm_df.is_empty() and "dbSNP_RS" in pharm_df.columns:
        df_variants = df_variants.join(pharm_df, left_on="ID", right_on="dbSNP_RS", how="left")

    # 6. 过滤高价值变异 (例如：致病性突变或有疾病关联的，以及罕见变异)
    # 过滤策略：
    # a. 保留 ClinVar 中有明确致病性 (Pathogenic/Likely_pathogenic) 的变异
    # b. 保留人群频率 (gnomAD AF_eas) 小于 1% (0.01) 且非同义突变/移码突变的变异 (这里简化为只看频率)
    # c. 排除没有 rsID 且没有任何注释的纯噪音
    
    logger.info(f"过滤前变异总数: {len(df_variants)}")
    
    # 过滤条件 1: ClinVar 明确致病
    cond_pathogenic = pl.col("ClinVar_Significance").str.contains("(?i)pathogenic")
    
    # 过滤条件 2: 罕见变异 (东亚人群频率 < 1% 或 未知频率)
    cond_rare = (pl.col("AF_eas") < 0.01) | (pl.col("AF_eas").is_null())
    
    # 组合过滤条件：致病的，或者 (罕见的 且 有基因符号的)
    df_filtered = df_variants.filter(
        cond_pathogenic | (cond_rare & (pl.col("GeneSymbol") != ""))
    )
    
    # 按照临床意义排序，把致病的放在前面
    df_sorted = df_filtered.sort(
        by=["ClinVar_Significance", "AF_eas"],
        descending=[True, False]
    )

    logger.info(f"过滤后剩余高价值变异数: {len(df_sorted)}")

    # 将 DataFrame 转换为字典列表
    variants_list = df_sorted.to_dicts()
    
    # 构建 JSON 数据结构
    report_data = {
        "metadata": {
            "user_id": user_id,
            "date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "gender": gender,
            "total_variants": len(df_variants),
            "filtered_variants": len(df_sorted)
        },
        "variants": variants_list # 输出过滤后的所有变异，移除 [:100] 的限制
    }
    
    # 写入 JSON 文件
    with open(out_file, 'w', encoding='utf-8') as f:
        json.dump(report_data, f, ensure_ascii=False, indent=2)
        
    logger.info(f"报告已生成: {out_file}")

# --- 主流程串联 ---

def main():
    parser = argparse.ArgumentParser(description="WGS/WES 自动化分析流水线")
    parser.add_argument("-u", "--user", required=True, help="用户编号 (例如: 10086)")
    parser.add_argument("--skip-base", action="store_true", help="跳过基础流 (fastp, bwa, bcftools call)")
    parser.add_argument("--skip-anno", action="store_true", help="跳过注释流 (bcftools annotate)")
    args = parser.parse_args()
    
    user_id = args.user
    
    # 初始化日志 (包含文件输出)
    global logger
    logger = setup_logger(user_id)
    
    user_dir = Path(f"/mnt/users/users/{user_id}")
    fq1 = user_dir / f"{user_id}_1.fq.gz"
    fq2 = user_dir / f"{user_id}_2.fq.gz"
    
    # 检查输入文件
    if not (fq1.exists() and fq2.exists()):
        logger.error(f"找不到用户 {user_id} 的 FASTQ 文件在 {user_dir} 下。")
        return
        
    out_dir = Path(f"/mnt/oss/reports/{user_id}")
    out_dir.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"开始处理用户: {user_id}")
    logger.info(f"输出目录: {out_dir}")
    
    # 初始化变量
    raw_vcf = out_dir / f"{user_id}_raw.vcf.gz"
    anno_vcf = out_dir / f"{user_id}_annotated.vcf.gz"
    report_file = out_dir / f"{user_id}_report.json"
    
    try:
        # 1. 基础流
        if not args.skip_base:
            logger.info("=== 开始阶段一：基础流 ===")
            # 移除 Fastp QC 步骤，直接使用原始数据进行比对
            bam_file = run_bwa_mem2(REF_GENOME, fq1, fq2, out_dir, user_id)
            raw_vcf = run_variant_calling(REF_GENOME, bam_file, out_dir, user_id)
        else:
            logger.info("跳过基础流...")
            
        # 2. 注释流
        if not args.skip_anno:
            logger.info("=== 开始阶段二：注释流 ===")
            if not raw_vcf.exists():
                raise FileNotFoundError(f"需要注释的 VCF 文件不存在: {raw_vcf}")
            anno_vcf = annotate_vcf(raw_vcf, out_dir, user_id)
        else:
            logger.info("跳过注释流...")
            
        # 3. 智能流
        logger.info("=== 开始阶段三：智能流 ===")
        vcf_to_parse = anno_vcf if anno_vcf.exists() else raw_vcf
        if not vcf_to_parse.exists():
             raise FileNotFoundError(f"需要解析的 VCF 文件不存在: {vcf_to_parse}")
             
        df_variants, _ = parse_vcf_to_polars(vcf_to_parse)
        _, gender = parse_vcf_to_polars(raw_vcf)
        omim_df, ctd_df, cosmic_df, gwas_df, pharm_df, hpo_data = load_knowledge_bases()
        generate_json_report(df_variants, omim_df, ctd_df, cosmic_df, gwas_df, pharm_df, hpo_data, report_file, user_id, gender)
        
        # 4. 祖源分析流 (ADMIXTURE)
        logger.info("=== 开始阶段四：祖源分析流 (ADMIXTURE) ===")
        ancestry_script = "/root/ancestry_ref/run_admixture.sh"
        if Path(ancestry_script).exists():
            logger.info(f"正在运行基于 CCDG 参考面板的 ADMIXTURE 祖源分析...")
            try:
                # 运行我们刚刚创建的 bash 脚本
                cmd = f"bash {ancestry_script} {vcf_to_parse} {user_id}"
                run_cmd(cmd, "ADMIXTURE 祖源分析")
                
                # 检查结果文件是否生成
                ancestry_result_file = Path(f"/root/ancestry_ref/output_{user_id}/ancestry_results.txt")
                if ancestry_result_file.exists():
                    logger.info(f"祖源分析完成，结果保存在: {ancestry_result_file}")
                    # 读取结果并记录到日志
                    with open(ancestry_result_file, 'r') as f:
                        props = f.read().strip().split()
                        if len(props) == 26:
                            logger.info(f"祖源比例 (K=26) 已获取")
                            
                            # 将祖源结果追加到 JSON 报告中
                            try:
                                import json
                                with open(report_file, 'r') as rf:
                                    report_data = json.load(rf)
                                    
                                report_data["ancestry"] = {
                                    f"Pop{i+1}": float(props[i]) for i in range(26)
                                }
                                
                                with open(report_file, 'w') as wf:
                                    json.dump(report_data, wf, indent=2)
                                logger.info("已将祖源分析结果追加到 JSON 报告中")
                            except Exception as e:
                                logger.error(f"追加祖源结果到 JSON 报告失败: {e}")
                        else:
                            logger.warning(f"祖源分析结果格式不符合预期 (期望 26 列，实际 {len(props)} 列)")
                else:
                    logger.warning("祖源分析脚本运行完毕，但未找到结果文件。")
            except Exception as e:
                logger.error(f"祖源分析失败: {e}")
        else:
            logger.warning(f"找不到祖源分析脚本 {ancestry_script}，跳过此步骤。")
            
        logger.info(f"🎉 用户 {user_id} 处理完成！")
        
    except Exception as e:
        logger.error(f"处理用户 {user_id} 时发生错误: {e}")

if __name__ == "__main__":
    main()
