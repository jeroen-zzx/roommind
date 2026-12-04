# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/jeroen-zzx/roommind/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                               |    Stmts |     Miss |   Cover |   Missing |
|------------------------------------------------------------------- | -------: | -------: | ------: | --------: |
| custom\_components/roommind/\_\_init\_\_.py                        |      152 |       83 |     45% |42-44, 50-77, 100-101, 107-145, 150-163, 179-202, 233, 237-241, 247-248, 267-268 |
| custom\_components/roommind/binary\_sensor.py                      |       80 |        0 |    100% |           |
| custom\_components/roommind/climate.py                             |      489 |        1 |     99% |       733 |
| custom\_components/roommind/config\_flow.py                        |       11 |       11 |      0% |      3-23 |
| custom\_components/roommind/const.py                               |      272 |        0 |    100% |           |
| custom\_components/roommind/control/\_\_init\_\_.py                |        0 |        0 |    100% |           |
| custom\_components/roommind/control/analytics\_simulator.py        |      244 |        2 |     99% |   86, 119 |
| custom\_components/roommind/control/direct\_valve.py               |      142 |        0 |    100% |           |
| custom\_components/roommind/control/mpc\_controller.py             |     1626 |       50 |     97% |290, 336-337, 412-413, 419-420, 432-442, 853-855, 937-944, 981-983, 1245, 2116, 2356, 2359, 2471-2473, 2498-2500, 2502-2512, 2541, 2655, 2740-2742, 2836-2838, 2863-2865, 3513, 3515, 3526, 3528, 3533, 3538, 3560, 3562 |
| custom\_components/roommind/control/mpc\_optimizer.py              |      475 |        2 |     99% |  709, 820 |
| custom\_components/roommind/control/residual\_heat.py              |       48 |        0 |    100% |           |
| custom\_components/roommind/control/solar.py                       |       83 |        1 |     99% |        75 |
| custom\_components/roommind/control/thermal\_model.py              |      574 |        2 |     99% | 531, 1345 |
| custom\_components/roommind/coordinator.py                         |     1971 |       39 |     98% |305-306, 704-705, 1767-1768, 1778, 1780, 2446, 2514, 2543-2544, 2595, 2807, 3037-3040, 3646, 3655, 3677, 3685, 3691, 3874, 3879-3884, 3888, 3916, 4145, 4181-4182, 4276-4277, 4296, 4347-4348, 4367-4372, 4389-4390 |
| custom\_components/roommind/deprecation.py                         |       56 |        0 |    100% |           |
| custom\_components/roommind/diagnostics.py                         |      253 |        0 |    100% |           |
| custom\_components/roommind/hybrid\_master/\_\_init\_\_.py         |      248 |       40 |     84% |96, 119-131, 159-161, 180, 184, 197, 254, 256, 283-286, 292-295, 301-305, 310, 313, 318, 323, 326, 354, 421-424 |
| custom\_components/roommind/hybrid\_master/circulation.py          |      145 |        0 |    100% |           |
| custom\_components/roommind/hybrid\_master/conflicts.py            |       27 |        0 |    100% |           |
| custom\_components/roommind/hybrid\_master/demand.py               |       78 |        9 |     88% |42, 45-46, 48, 57, 85, 93-103, 150 |
| custom\_components/roommind/hybrid\_master/escalation.py           |      187 |       36 |     81% |78-93, 106-127, 164, 257, 340-345 |
| custom\_components/roommind/hybrid\_master/heat\_source.py         |      186 |        5 |     97% |112, 123, 129-130, 172 |
| custom\_components/roommind/hybrid\_master/master\_sync.py         |       90 |       23 |     74% |30-31, 33, 43, 45, 52, 57, 63, 89, 116-119, 133, 138-157 |
| custom\_components/roommind/hybrid\_master/models.py               |      110 |        3 |     97% | 23-24, 26 |
| custom\_components/roommind/hybrid\_master/persistence.py          |      111 |       15 |     86% |42-43, 101, 106, 110, 126-127, 155, 160-161, 203-205, 208, 213-214 |
| custom\_components/roommind/hybrid\_master/room\_demand.py         |       62 |        5 |     92% |48, 51-52, 59, 102 |
| custom\_components/roommind/hybrid\_master/schema.py               |       90 |        0 |    100% |           |
| custom\_components/roommind/hybrid\_master/sensor.py               |       64 |        0 |    100% |           |
| custom\_components/roommind/hybrid\_master/storage.py              |       12 |        4 |     67% |87-88, 93-94 |
| custom\_components/roommind/hybrid\_master/websocket.py            |       28 |        3 |     89% |     58-61 |
| custom\_components/roommind/managers/\_\_init\_\_.py               |        0 |        0 |    100% |           |
| custom\_components/roommind/managers/ac\_coil\_dry\_manager.py     |      253 |        0 |    100% |           |
| custom\_components/roommind/managers/ac\_dry\_manager.py           |      206 |        0 |    100% |           |
| custom\_components/roommind/managers/air\_quality\_manager.py      |      148 |        0 |    100% |           |
| custom\_components/roommind/managers/compressor\_group\_manager.py |      326 |        3 |     99% |171, 334, 424 |
| custom\_components/roommind/managers/cover\_manager.py             |      227 |        0 |    100% |           |
| custom\_components/roommind/managers/cover\_orchestrator.py        |      302 |        1 |     99% |       218 |
| custom\_components/roommind/managers/device\_setpoint\_tracker.py  |      154 |        0 |    100% |           |
| custom\_components/roommind/managers/ekf\_training\_manager.py     |       71 |        0 |    100% |           |
| custom\_components/roommind/managers/head\_offset\_tracker.py      |       67 |        2 |     97% |    97, 99 |
| custom\_components/roommind/managers/heat\_source\_orchestrator.py |      126 |        2 |     98% |   69, 202 |
| custom\_components/roommind/managers/humidity\_manager.py          |       97 |        0 |    100% |           |
| custom\_components/roommind/managers/mold\_manager.py              |      115 |        0 |    100% |           |
| custom\_components/roommind/managers/price\_manager.py             |       87 |        0 |    100% |           |
| custom\_components/roommind/managers/recent\_temps.py              |       66 |        0 |    100% |           |
| custom\_components/roommind/managers/residual\_heat\_tracker.py    |      202 |        4 |     98% |150, 153, 222-223 |
| custom\_components/roommind/managers/room\_fan\_manager.py         |       56 |        0 |    100% |           |
| custom\_components/roommind/managers/solar\_sensor\_manager.py     |      285 |        1 |     99% |       347 |
| custom\_components/roommind/managers/valve\_manager.py             |      112 |        0 |    100% |           |
| custom\_components/roommind/managers/weather\_manager.py           |       59 |        0 |    100% |           |
| custom\_components/roommind/managers/window\_manager.py            |       93 |        0 |    100% |           |
| custom\_components/roommind/repairs.py                             |       15 |        0 |    100% |           |
| custom\_components/roommind/sensor.py                              |       56 |        0 |    100% |           |
| custom\_components/roommind/services/\_\_init\_\_.py               |        0 |        0 |    100% |           |
| custom\_components/roommind/services/analytics\_service.py         |      232 |        0 |    100% |           |
| custom\_components/roommind/services/analytics\_stats.py           |      205 |        4 |     98% |80, 109, 117, 159 |
| custom\_components/roommind/services/model\_backtest.py            |       77 |        0 |    100% |           |
| custom\_components/roommind/store.py                               |      186 |        0 |    100% |           |
| custom\_components/roommind/switch.py                              |      114 |        0 |    100% |           |
| custom\_components/roommind/utils/\_\_init\_\_.py                  |        0 |        0 |    100% |           |
| custom\_components/roommind/utils/area\_utils.py                   |       36 |        0 |    100% |           |
| custom\_components/roommind/utils/device\_utils.py                 |      211 |        0 |    100% |           |
| custom\_components/roommind/utils/history\_store.py                |      186 |        2 |     99% |     98-99 |
| custom\_components/roommind/utils/mold\_utils.py                   |       34 |        0 |    100% |           |
| custom\_components/roommind/utils/notification\_utils.py           |      126 |        0 |    100% |           |
| custom\_components/roommind/utils/presence\_utils.py               |       59 |        0 |    100% |           |
| custom\_components/roommind/utils/price\_utils.py                  |      201 |        2 |     99% |   90, 176 |
| custom\_components/roommind/utils/schedule\_utils.py               |      347 |        3 |     99% |   533-535 |
| custom\_components/roommind/utils/sensor\_utils.py                 |       29 |        1 |     97% |        25 |
| custom\_components/roommind/utils/temp\_utils.py                   |       26 |        0 |    100% |           |
| custom\_components/roommind/websocket\_api.py                      |      425 |        3 |     99% |853, 1123-1128 |
| **TOTAL**                                                          | **13531** |  **362** | **97%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/jeroen-zzx/roommind/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/jeroen-zzx/roommind/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/jeroen-zzx/roommind/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/jeroen-zzx/roommind/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fjeroen-zzx%2Froommind%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/jeroen-zzx/roommind/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.