import json
import sys

report_file = sys.argv[1]
ancestry_file = sys.argv[2]

# The order of populations in the .pop file when sorted by unique values
# This corresponds to the columns in the admixture .Q output
POPULATIONS = [
    "ACB", "ASW", "BEB", "CDX", "CEU", "CHB", "CHS", "CLM", "ESN", "FIN",
    "GBR", "GIH", "GWD", "IBS", "ITU", "JPT", "KHV", "LWK", "MSL", "MXL",
    "PEL", "PJL", "PUR", "STU", "TSI", "YRI"
]

try:
    with open(ancestry_file, 'r') as f:
        props = f.read().strip().split()
        
    if len(props) == 26:
        with open(report_file, 'r') as rf:
            report_data = json.load(rf)
            
        ancestry_data = {}
        for i, pop in enumerate(POPULATIONS):
            ancestry_data[pop] = float(props[i])
            
        report_data["ancestry"] = ancestry_data
        
        with open(report_file, 'w') as wf:
            json.dump(report_data, wf, indent=2)
        print("Successfully appended 26-population ancestry data to JSON report.")
    elif len(props) == 5:
        # Fallback for old data
        with open(report_file, 'r') as rf:
            report_data = json.load(rf)
            
        report_data["ancestry"] = {
            "EUR": float(props[0]),
            "EAS": float(props[1]),
            "AFR": float(props[2]),
            "AMR": float(props[3]),
            "SAS": float(props[4])
        }
        
        with open(report_file, 'w') as wf:
            json.dump(report_data, wf, indent=2)
        print("Successfully appended 5-population ancestry data to JSON report.")
    else:
        print(f"Ancestry file contains {len(props)} proportions, expected 26 or 5.")
except Exception as e:
    print(f"Error: {e}")
