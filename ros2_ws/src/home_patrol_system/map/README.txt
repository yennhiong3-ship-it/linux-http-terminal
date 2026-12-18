这个目录是地图目录。

正常运行后会有：
  home.pgm    栅格地图图像，Nav2 读这个
  home.yaml   地图配置（分辨率、原点、阈值）

生成方式：
  bash ~/ros2_ws/src/home_patrol_system/home_patrol/scripts/save_map.sh

注意：
1. home.yaml 里的 image 写的是相对文件名，pgm 和 yaml 必须同目录。
2. 换场景要重新建图并覆盖，否则导航会撞墙。
3. 覆盖前建议改名留档：home_2026-12-13.yaml。
