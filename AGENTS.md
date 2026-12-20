# Permission simulator

The application and its web interface live in simulator.py. Each example is an independent in-memory site. Keep the simulator self-contained and use the Python standard library.

Run the regression suite from the repository root with `python3 -m unittest -v`. Some tests bind an ephemeral loopback port. For interactive testing run `python3 simulator.py --no-browser --port 8000`. No setup script, tenant credentials or Microsoft services are required.
