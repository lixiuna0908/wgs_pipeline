import polars as pl

omim_file = "/mnt/oss/databases/txt/genemap2.txt"

# Read keeping the header row which starts with # Chromosome
with open(omim_file, 'r') as f:
    for line in f:
        if line.startswith("# Chromosome"):
            headers = line.strip().strip("# ").split('\t')
            break

omim_df = pl.read_csv(omim_file, separator='\t', comment_prefix='#', has_header=False, infer_schema_length=10000, ignore_errors=True)
omim_df.columns = headers

# Select relevant columns and rename for joining
omim_df = omim_df.select([
    pl.col("Approved Gene Symbol").alias("GeneSymbol"),
    pl.col("Phenotypes").alias("OMIM_Phenotypes"),
    pl.col("MIM Number").alias("OMIM_MIM_Number")
]).drop_nulls(subset=["GeneSymbol"])

print(omim_df.head())
