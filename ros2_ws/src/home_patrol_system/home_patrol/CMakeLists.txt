cmake_minimum_required(VERSION 3.8)
project(home_patrol)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)

# 本包节点全部用 Python(rclpy) 编写，无需编译 C++。
# 之所以不上 C++：这一版是要拿到另一台没验证过的机器上跑通，
# Python 省掉编译环节，出问题只看运行日志，排查面更小。
install(PROGRAMS
  src/map_diff_detector.py
  src/anomaly_capture.py
  src/patrol_mission.py
  src/teleop_and_save.py
  src/place_obstacle.py
  scripts/add_obs
  scripts/rm_obs
  DESTINATION lib/${PROJECT_NAME}
)

install(DIRECTORY
  launch
  config
  DESTINATION share/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  set(ament_cmake_copyright_FOUND TRUE)
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
