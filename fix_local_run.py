import subprocess
import os

env = dict(os.environ)

print("Starting clean run via notebook directly since MaxFrame needs the client to stay alive for fetching DAG results and driving the next steps.")

# MaxFrame requires the local python process to stay connected to orchestrate the DAGs
# Since we killed it, the session went to SUCCESS but the client wasn't there to trigger the write_oss step.

# Let's restart the submission in a tmux/nohup properly
