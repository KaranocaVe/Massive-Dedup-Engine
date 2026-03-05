import json

with open("Competition/dedup_starter.ipynb", "r") as f:
    nb = json.load(f)

for cell in nb["cells"]:
    if cell["cell_type"] == "code":
        new_source = []
        for line in cell["source"]:
            # Need to update SHORT_LSH_NUM_PERM default to 160 just in case
            if "SHORT_LSH_NUM_PERM = int(os.getenv" in line:
                line = '    "SHORT_LSH_NUM_PERM = int(os.getenv(\\"SHORT_LSH_NUM_PERM\\", \\"160\\"))\\n",\n'
            elif "SHORT_LSH_BAND_SIZE = int(os.getenv" in line:
                line = '    "SHORT_LSH_BAND_SIZE = int(os.getenv(\\"SHORT_LSH_BAND_SIZE\\", \\"4\\"))\\n",\n'
            elif "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv" in line:
                line = '    "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv(\\"SHORT_LSH_MIN_BAND_VOTES\\", \\"1\\"))\\n",\n'
            elif "SHORT_LSH_NGRAM_N = int(os.getenv" in line:
                line = '    "SHORT_LSH_NGRAM_N = int(os.getenv(\\"SHORT_LSH_NGRAM_N\\", \\"3\\"))\\n",\n'
            
            # E class improvements
            elif "TEMPLATE_SAMPLE_FRAC = float(os.getenv" in line:
                line = '    "TEMPLATE_SAMPLE_FRAC = float(os.getenv(\\"TEMPLATE_SAMPLE_FRAC\\", \\"0.04\\"))\\n",\n'
            
            new_source.append(line)
        cell["source"] = new_source

with open("Competition/dedup_starter_patched_v8.ipynb", "w") as f:
    json.dump(nb, f, indent=1)
