import os
import uvicorn

if __name__ == "__main__":
    # The launcher reserves this socket before spawning us, avoiding port races.
    inherited_fd = os.environ.get("TANKSIM_LISTEN_FD")
    uvicorn.run("tanksim.server.app:app", host="127.0.0.1", port=8000,
                fd=int(inherited_fd) if inherited_fd is not None else None,
                ws="websockets-sansio", access_log=False)
