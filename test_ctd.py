import polars as pl
ctd_df = pl.read_parquet('/mnt/oss/databases/CTD/human_gene_disease.parquet')
ctd_df = ctd_df.select([
    pl.col("c0").alias("GeneSymbol"),
    pl.col("c2").alias("CTD_DiseaseName"),
    pl.col("c3").alias("CTD_DiseaseID")
])
# group by GeneSymbol
ctd_df = ctd_df.group_by("GeneSymbol").agg([
    pl.col("CTD_DiseaseName").unique().alias("CTD_DiseaseNames")
])
print(ctd_df.head())
