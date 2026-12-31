# dog-feeder-monitor

Uses an RTSP camera (for example, a Tapo C110) to confirm that the dog's automatic feeder dropped the food. If little or nothing drops, or if the camera fails, it exits with an error code so that your task scheduler can email you. If all goes well, it stays quiet.

![Illustrated examples: empty bowl, normal portion, too little food and infrared](docs/examples.svg)

*Illustrations only. The dashed circle is the analyzed area.*

## How it works

```mermaid
flowchart TD
    A["Task scheduler, 1 minute before the meal"] --> B["Read the camera video"]
    B --> C{"Did the camera respond?"}
    C -->|No| X["Failed: code 1"]
    C -->|Yes| D["Crop the bowl and skip frames with movement"]
    D --> E{"Was the bowl visible before and after?"}
    E -->|No| Y["Inconclusive: code 2"]
    E -->|Yes| F["Estimate how many grams dropped"]
    F --> G{"Did at least 60% of the expected amount drop?"}
    G -->|Yes| H["OK: code 0, no alert"]
    G -->|"No, and the bowl was visible"| X
    G -->|"No, but something covered it"| Y
    X --> M["The scheduler sends an email"]
    Y --> M
```

1. One minute before each meal, it reads the camera video (2 frames per second, for 3 minutes).
2. It measures how much of the bowl has kibble texture. It skips frames where the dog is covering the bowl or eating.
3. It converts that into grams, based on your calibration, and subtracts what was already there.
4. It prints the result, saves a photo in `data/` and exits with code 0 (ok), 1 (failed) or 2 (inconclusive).
5. If the code is not 0, the scheduler emails you the result. This also covers failures in Docker itself.

## Installation

You need an always-on machine on the same network as the camera, with Docker (including Docker Compose) and a task scheduler: a server, a mini PC or a NAS.

1. Create an RTSP user on the camera (on Tapo cameras, this is the **Camera Account**, in the app's advanced settings). It is also a good idea to give the camera a fixed IP in your router.
2. Download the [project ZIP](https://github.com/gonced8/dog-feeder-monitor/archive/refs/heads/main.zip), extract it and rename the folder to `dog-feeder-monitor`.
3. Inside it, create an empty folder called `data`, copy `config.example.toml` to `config.toml` and fill in the camera address. That file will hold the password, so restrict access to the folder.
4. Copy the folder to the machine that will run it.
5. Build the image (see below how to run the commands):

   ```bash
   docker compose build
   ```

6. With the camera in its final position, take a photo and open `data/snapshot.jpg`. Adjust `[bowl]` in `config.toml` and repeat until the circle covers the **bottom** of the bowl, without the rim:

   ```bash
   docker compose run --rm -T feeder snapshot
   ```

7. Calibrate and schedule the checks (see below).

If a firewall filters container traffic, containers need outbound access to DNS (port 53), HTTP and HTTPS (80 and 443, only for the build) and the camera's RTSP port (usually 554).

### Running the commands

**With a terminal:** run them inside the project folder.

**Without a terminal** (for example, on a NAS managed from the browser): create a task in the scheduler that you only run manually, with a user that is allowed to use Docker. At each step, replace the command in the middle. The output goes to `data/log.txt`:

```bash
cd /path/to/dog-feeder-monitor && docker compose build > data/log.txt 2>&1
```

If the scheduler cannot find `docker`, use the full path, for example `/usr/local/bin/docker`.

## Calibration

Start with the empty bowl:

```bash
docker compose run --rm -T feeder calibrate 0
```

This also saves a reference photo of the empty bowl. From then on, every run finds the rim of the bowl and moves the circle to match, as long as the bowl or the camera moved only slightly (up to 25 pixels at 1280x720). If it moved further, the check is inconclusive.

Then let the feeder drop a small, a normal and a double amount (the last one covers food left over from the previous meal). For each one, run the same command with the **actual weight** in grams instead of `0`.

Do everything twice, with the lights on and in the dark, with the camera in infrared. The mode is detected automatically, and checks fail in a mode that is not calibrated. If you change the camera, the bowl, the circle or `texture`, delete `data/calibration.json` and the `data/reference-*.png` files, and calibrate again.

To find out how many grams each feeder dose gives, see the [measurement example](docs/doses.md).

## Scheduling

Create one daily task per meal, **1 minute before** the food drops. For example:

| Meal | Task time |
|---|---|
| 07:00 | 06:59 |
| 12:00 | 11:59 |
| 17:00 | 16:59 |
| 23:00 | 22:59 |

The command is always the same, where 55 is the expected amount in grams:

```bash
cd /path/to/dog-feeder-monitor && docker compose run --rm -T feeder check 55
```

**Scheduler with email alerts:** enable emails **only when the task ends with an error**. Do not redirect the output to a file here, so that it is included in the email.

**cron:** it only sends email if the machine is set up for it, and it does so whenever there is output. So print the result only on error:

```cron
MAILTO=you@example.com
59 6,11,16,22 * * * cd /path/to/dog-feeder-monitor && { r=$(docker compose run --rm -T feeder check 55 2>&1) || echo "$r"; }
```

To test the alert, run the check from the scheduler with an empty bowl, outside meal times: you should get an email after 3 minutes.

The clocks on the feeder and on the machine must be right. If you change a meal, change its task too.

## Limitations

- It can tell "nothing", "about half" and "normal" apart, but not 45 g from 50 g.
- If the dog covers the bowl from the very first moment, the result is inconclusive and you get an email, even if the food did drop.
- If the machine or the internet goes down, there is no alert at all.
- The email only contains text. The photo stays in `data/`.
- It does not replace someone who can go and check on the dog.

## Tests

`tests/simulate.py` generates simulated videos (normal portion, failure, dog eating, infrared, camera down) and checks the exit codes:

```bash
docker compose build && docker compose run --rm --entrypoint python -v ./tests/simulate.py:/simulate.py:ro feeder /simulate.py
```

## Privacy

`config.toml` (camera password) and `data/` (photos of your home) are in `.gitignore`. Never publish them.

## License

[GPL-3.0](LICENSE)
