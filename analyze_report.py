import json
import collections

try:
    with open("/mnt/oss/reports/10086/10086_report.json", "r") as f:
        data = json.load(f)
        
    variants = data.get("variants", [])
    print(f"--- 报告基础信息 ---")
    print(f"总变异数量: {len(variants)}")
    
    if "ancestry" in data:
        print(f"\n--- 祖源成分 (Top 5) ---")
        ancestry = data["ancestry"]
        sorted_ancestry = sorted(ancestry.items(), key=lambda x: x[1], reverse=True)[:5]
        for k, v in sorted_ancestry:
            print(f"{k}: {v:.2%}")
            
    print(f"\n--- 临床意义 (ClinVar) 统计 ---")
    clinvar_stats = collections.Counter()
    for v in variants:
        sig = v.get("ClinVar_Significance", "Unknown")
        clinvar_stats[sig] += 1
    
    for sig, count in clinvar_stats.most_common():
        print(f"{sig}: {count}")
        
    print(f"\n--- 高风险变异示例 (Pathogenic / Likely pathogenic) ---")
    high_risk = [v for v in variants if "pathogenic" in str(v.get("ClinVar_Significance", "")).lower()]
    for i, v in enumerate(high_risk[:3]):
        print(f"\n变异 {i+1}: {v.get('CHROM')}:{v.get('POS')} {v.get('REF')}->{v.get('ALT')}")
        print(f"基因: {v.get('GeneSymbol')}")
        print(f"临床意义: {v.get('ClinVar_Significance')}")
        if v.get("OMIM_Phenotypes"):
            print(f"OMIM 疾病: {v.get('OMIM_Phenotypes')}")
        if v.get("CTD_DiseaseNames"):
            print(f"CTD 疾病: {v.get('CTD_DiseaseNames')}")
            
    print(f"\n--- 包含表型/疾病描述的变异示例 ---")
    with_pheno = [v for v in variants if v.get("OMIM_Phenotypes") or v.get("CTD_DiseaseNames")]
    print(f"包含表型/疾病描述的变异总数: {len(with_pheno)}")
    for i, v in enumerate([x for x in with_pheno if x not in high_risk][:3]):
        print(f"\n变异: {v.get('CHROM')}:{v.get('POS')} {v.get('REF')}->{v.get('ALT')}")
        print(f"基因: {v.get('GeneSymbol')}")
        if v.get("OMIM_Phenotypes"):
            print(f"OMIM 疾病: {v.get('OMIM_Phenotypes')}")
        if v.get("CTD_DiseaseNames"):
            print(f"CTD 疾病: {v.get('CTD_DiseaseNames')}")

except Exception as e:
    print(f"解析错误: {e}")
