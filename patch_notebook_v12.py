import json

with open("Competition/dedup_starter.ipynb", "r") as f:
    nb = json.load(f)

for cell in nb["cells"]:
    if cell["cell_type"] == "code":
        new_source = []
        for line in cell["source"]:
            if "SHORT_LSH_NUM_PERM = int(os.getenv" in line:
                line = '    "SHORT_LSH_NUM_PERM = int(os.getenv(\\"SHORT_LSH_NUM_PERM\\", \\"256\\"))\\n",\n'
            elif "SHORT_LSH_BAND_SIZE = int(os.getenv" in line:
                line = '    "SHORT_LSH_BAND_SIZE = int(os.getenv(\\"SHORT_LSH_BAND_SIZE\\", \\"4\\"))\\n",\n'
            elif "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv" in line:
                line = '    "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv(\\"SHORT_LSH_MIN_BAND_VOTES\\", \\"1\\"))\\n",\n'
            elif "SHORT_LSH_NGRAM_N = int(os.getenv" in line:
                line = '    "SHORT_LSH_NGRAM_N = int(os.getenv(\\"SHORT_LSH_NGRAM_N\\", \\"3\\"))\\n",\n'
            elif "SHORT_LSH_BUCKET_TOP_K = int(os.getenv" in line:
                line = '    "SHORT_LSH_BUCKET_TOP_K = int(os.getenv(\\"SHORT_LSH_BUCKET_TOP_K\\", \\"10\\"))\\n",\n'
            elif "SHORT_LSH_TOP_CANDIDATES = int(os.getenv" in line:
                line = '    "SHORT_LSH_TOP_CANDIDATES = int(os.getenv(\\"SHORT_LSH_TOP_CANDIDATES\\", \\"150\\"))\\n",\n'
            
            elif "TEMPLATE_SAMPLE_FRAC = float(os.getenv" in line:
                line = '    "TEMPLATE_SAMPLE_FRAC = float(os.getenv(\\"TEMPLATE_SAMPLE_FRAC\\", \\"0.03\\"))\\n",\n'
            elif "TEMPLATE_MIN_COUNT_IN_SAMPLE = int(os.getenv" in line:
                line = '    "TEMPLATE_MIN_COUNT_IN_SAMPLE = int(os.getenv(\\"TEMPLATE_MIN_COUNT_IN_SAMPLE\\", \\"15\\"))\\n",\n'
            elif "TEMPLATE_MAX = int(os.getenv" in line:
                line = '    "TEMPLATE_MAX = int(os.getenv(\\"TEMPLATE_MAX\\", \\"100000\\"))\\n",\n'
            
            elif "MIN_BAND_VOTES = int(os.getenv(\"MIN_BAND_VOTES\"" in line:
                line = '    "MIN_BAND_VOTES = int(os.getenv(\\"MIN_BAND_VOTES\\", \\"3\\"))\\n",\n'
            elif "LONG_VERIFY_TOP_CANDIDATES = int(os.getenv" in line:
                line = '    "LONG_VERIFY_TOP_CANDIDATES = int(os.getenv(\\"LONG_VERIFY_TOP_CANDIDATES\\", \\"5\\"))\\n",\n'
            
            new_source.append(line)
        cell["source"] = new_source

with open("Competition/dedup_starter.ipynb", "w") as f:
    json.dump(nb, f, indent=1)
