import json

with open("Competition/dedup_starter.ipynb", "r") as f:
    nb = json.load(f)

for cell in nb["cells"]:
    if cell["cell_type"] == "code":
        new_source = []
        for line in cell["source"]:
            if "SHORT_EDIT_THRESHOLD = float(os.getenv" in line:
                line = '    "SHORT_EDIT_THRESHOLD = float(os.getenv(\\"SHORT_EDIT_THRESHOLD\\", \\"0.88\\"))\\n",\n'
            elif "SHORT_LSH_NUM_PERM = int(os.getenv" in line:
                line = '    "SHORT_LSH_NUM_PERM = int(os.getenv(\\"SHORT_LSH_NUM_PERM\\", \\"128\\"))\\n",\n'
            elif "SHORT_LSH_BAND_SIZE = int(os.getenv" in line:
                line = '    "SHORT_LSH_BAND_SIZE = int(os.getenv(\\"SHORT_LSH_BAND_SIZE\\", \\"4\\"))\\n",\n'
            elif "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv" in line:
                line = '    "SHORT_LSH_MIN_BAND_VOTES = int(os.getenv(\\"SHORT_LSH_MIN_BAND_VOTES\\", \\"2\\"))\\n",\n'
            elif "SHORT_LSH_NGRAM_N = int(os.getenv" in line:
                line = '    "SHORT_LSH_NGRAM_N = int(os.getenv(\\"SHORT_LSH_NGRAM_N\\", \\"2\\"))\\n",\n'
            elif "SHORT_LSH_BUCKET_TOP_K = int(os.getenv" in line:
                line = '    "SHORT_LSH_BUCKET_TOP_K = int(os.getenv(\\"SHORT_LSH_BUCKET_TOP_K\\", \\"8\\"))\\n",\n'
            elif "SHORT_LSH_TOP_CANDIDATES = int(os.getenv" in line:
                line = '    "SHORT_LSH_TOP_CANDIDATES = int(os.getenv(\\"SHORT_LSH_TOP_CANDIDATES\\", \\"40\\"))\\n",\n'
            
            # E class improvements
            elif "TEMPLATE_MIN_COUNT_IN_SAMPLE = int(os.getenv" in line:
                line = '    "TEMPLATE_MIN_COUNT_IN_SAMPLE = int(os.getenv(\\"TEMPLATE_MIN_COUNT_IN_SAMPLE\\", \\"10\\"))\\n",\n'
            elif "TEMPLATE_MAX = int(os.getenv" in line:
                line = '    "TEMPLATE_MAX = int(os.getenv(\\"TEMPLATE_MAX\\", \\"100000\\"))\\n",\n'
            elif "BOILERPLATE_HEAD_SEGS = int(os.getenv" in line:
                line = '    "BOILERPLATE_HEAD_SEGS = int(os.getenv(\\"BOILERPLATE_HEAD_SEGS\\", \\"120\\"))\\n",\n'
            elif "BOILERPLATE_TAIL_SEGS = int(os.getenv" in line:
                line = '    "BOILERPLATE_TAIL_SEGS = int(os.getenv(\\"BOILERPLATE_TAIL_SEGS\\", \\"120\\"))\\n",\n'

            # A/B class improvements
            elif "LONG_VERIFY_JACCARD = os.getenv" in line:
                line = '    "LONG_VERIFY_JACCARD = os.getenv(\\"LONG_VERIFY_JACCARD\\", \\"1\\").strip().lower() in {\\"1\\", \\"true\\", \\"yes\\"}\\n",\n'
            elif "MIN_BAND_VOTES = int(os.getenv(\"MIN_BAND_VOTES\"" in line:
                line = '    "MIN_BAND_VOTES = int(os.getenv(\\"MIN_BAND_VOTES\\", \\"3\\"))\\n",\n'
            elif "LONG_VERIFY_THRESHOLD = float(os.getenv" in line:
                line = '    "LONG_VERIFY_THRESHOLD = float(os.getenv(\\"LONG_VERIFY_THRESHOLD\\", \\"0.85\\"))\\n",\n'
            elif "LONG_VERIFY_TOP_CANDIDATES = int(os.getenv" in line:
                line = '    "LONG_VERIFY_TOP_CANDIDATES = int(os.getenv(\\"LONG_VERIFY_TOP_CANDIDATES\\", \\"5\\"))\\n",\n'
            elif "LONG_VERIFY_SAMPLE_BITS = int(os.getenv" in line:
                # keep 6 or 7
                pass

            new_source.append(line)
        cell["source"] = new_source

with open("Competition/dedup_starter_patched.ipynb", "w") as f:
    json.dump(nb, f, indent=1)
