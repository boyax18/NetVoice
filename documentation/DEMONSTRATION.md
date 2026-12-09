# Demonstration procedure

Use this procedure for the final demonstration (FIN-03). Record each step's actual outcome in `TEST_REPORT.md`; do not mark a step as demonstrated unless it was performed with the stated devices.

## Device requirements

| Scenario | Minimum devices |
|---|---|
| Two-way voice | Laptop server + 2 phones |
| One speaker, multiple listeners | Laptop server + 3 phones |
| Two independent concurrent sessions | Laptop server + 4 phones |
| Single-phone checks (connection, UI, phone→laptop voice) | Laptop server + 1 phone + simulated client |

## Setup (5 minutes)

1. Use an authorized test LAN with **no WAN/internet uplink**. Show its internet status as offline.
2. Laptop and phones on the router's Wi-Fi. On phones, turn **mobile data off** and show airplane-mode-with-Wi-Fi or the status bar without a cellular data icon.
3. Show the band in each phone's Wi-Fi details (2.4 GHz or 5 GHz) and note it.
4. Start the server: `python server\main.py`. Point out TCP 6000/UDP 6001 and the laptop IP.
5. Optional: start Wireshark on the laptop's Wi-Fi adapter with filter `tcp.port == 6000 || udp.port == 6001`. Wireshark registers TCP 6000 as the X11 port, so add Decode As › TCP port 6000 › none/data (TShark: `-d tcp.port==6000,data -d udp.port==6001,data`) to read the NetVoice frames as raw bytes.

## Steps

| # | Action | Expected result |
|---|---|---|
| 1 | Connect each phone with a different username | Each phone lists all connected users |
| 2 | Phones A and B join **General** | Both show "In group: General · 2 member(s)" |
| 3 | A holds PTT and speaks; then B holds and replies | The listener hears clear speech; both screens show the current speaker |
| 4 | A and B press PTT at the same moment | Only one is granted; the other shows "… is speaking" |
| 5 | (3 phones) C joins General; A speaks | B and C both hear A |
| 6 | With A in General, B leaves the channel and stays online. A taps B after the floor clears | B appears as **Idle · online** and enters the private call immediately. After the call ends, A returns to General and B returns to the lobby |
| 6a | A and B are in General again. A taps B in **People** and B taps **Decline** | A sees "B declined". Both stay in General |
| 6b | A taps B again and B taps **Accept** after the floor clears | Until B accepts, both stay in General. Then A and B enter a private call and a third phone in General hears no private audio |
| 6c | A taps **End private call** after the floor clears | A and B both return to General |
| 7 | (4 phones) B and D join **Staff**; A and C start a private call | Both sessions can speak at the same time; no cross-talk |
| 8 | A holds PTT and closes the app or turns off Wi-Fi | Others see the speaker cleared within 15 s; they can talk again |
| 9 | Stop the test server (Ctrl+C), wait, start it again | Phones show the connection form during retries. If the IP is unchanged, they reconnect and rejoin their group. If the IP changed, enter the current address from the server console |
| 10 | In Wireshark, show TCP 6000 JSON control frames and UDP 6001 voice datagrams (660 bytes, ~50/s per speaker) | Control and voice traffic visible on the local network only |
| 11 | (Optional) Start with `--floor global` and repeat step 7 | Only one speaker on the whole server |

## Statements to make accurately

- NetVoice uses the router's existing Wi-Fi. It works on 2.4 GHz or 5 GHz because the hardware provides those bands; NetVoice does not control frequencies.
- Voice is not encrypted. The tokens only bind packets to connections on a trusted network.
- Cross-router operation requires an existing permitted IPv4 path for TCP and UDP. Record whether it was physically demonstrated. Isolated networks without that path cannot connect.
