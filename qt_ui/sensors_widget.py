import functools
import os
import pathlib
import time

import numpy as np
from PySide6.QtCore import Qt, Signal, QTimer
from pyqtgraph import GraphicsLayoutWidget

from funscript.collect_funscripts import Resource
from net.media_source.vlc import VLC
from net.media_source.kodi import Kodi
from qt_ui.additional_search_paths_dialog import AdditionalSearchPathsDialog
from qt_ui.device_wizard.axes import AxisEnum

from PySide6 import QtCore, QtWidgets
from PySide6.QtGui import QIcon, QFont
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QWidget, QTreeWidgetItem, QFormLayout, QVBoxLayout, \
    QGroupBox, QLabel

from net.media_source.heresphere import HereSphere
from net.media_source.interface import MediaConnectionState
from qt_ui.file_dialog import FileDialog
from qt_ui.sensors.as5311_absolute_node import AS5311AbsoluteSensorNode
from qt_ui.sensors.as5311_highpass_node import AS5311HighPassNode
from qt_ui.sensors.as5311_edging_node import AS5311EdgingNode
from qt_ui.sensors.as5311_velocity_node import AS5311VelocitySensorNode
from qt_ui.sensors.imu_hip_thrust_node import IMUHipThrustNode
from qt_ui.sensors.imu_velocity_node import IMUVelocityNode
from qt_ui.sensors.pressure_absolute_node import PressureAbsoluteSensorNode
from qt_ui.sensors.pressure_depletion_node import PressureDepletionSensorNode
from qt_ui.sensors.sensor_category import SensorCategory, SensorCategoryPressure, SensorCategoryAS5311, \
    SensorCategoryIMU
from qt_ui.sensors.sensor_node_interface import SensorNodeInterface
from qt_ui.sensors_widget_ui import Ui_SensorsWidget


from stim_math.sensors.as5311 import AS5311Data
from stim_math.sensors.imu import IMUData
from stim_math.sensors.pressure import PressureData


class SensorsWidget(QWidget, Ui_SensorsWidget):
    def __init__(self):
        QWidget.__init__(self)
        self.setupUi(self)

        self.treeWidget.header().resizeSection(0, 120)
        self.treeWidget.header().resizeSection(1, 40)

        # remove any useless pages
        while self.stackedWidget.count():
            self.stackedWidget.removeWidget(self.stackedWidget.currentWidget())

        self.page_empty = QWidget()
        self.stackedWidget.addWidget(self.page_empty)
        self.stackedWidget.setCurrentIndex(0)

        larger_font = QFont()
        larger_font.setPointSize(12)

        category_imu = SensorCategoryIMU()
        self.new_imu_sensor_data_from_device.connect(category_imu.sensor_data_from_device)
        self.new_imu_sensor_data_from_network.connect(category_imu.sensor_data_from_network)
        category_as5311 = SensorCategoryAS5311()
        self.new_as5311_sensor_data_from_device.connect(category_as5311.sensor_data_from_device)
        self.new_as5311_sensor_data_from_network.connect(category_as5311.sensor_data_from_network)
        category_as5311.device_data_calibrated.connect(self.as5311_device_data_calibrated)
        self.new_device_uptime.connect(category_as5311.device_uptime_received)
        self.category_as5311 = category_as5311
        category_pressure = SensorCategoryPressure()
        self.new_pressure_sensor_data_from_device.connect(category_pressure.sensor_data_from_device)
        self.new_pressure_sensor_data_from_network.connect(category_pressure.sensor_data_from_network)

        self.structure = {
            category_imu : [
                IMUHipThrustNode(),
                IMUVelocityNode(),
            ],
            category_as5311: [
                AS5311AbsoluteSensorNode(),
                AS5311HighPassNode(),
                AS5311VelocitySensorNode(),
                # AS5311EdgingNode(),
            ],
            category_pressure: [
                PressureAbsoluteSensorNode(),
                PressureDepletionSensorNode(),
            ]
        }

        self.treeWidget.clear()
        for category_class, nodes in self.structure.items():
            category_class: SensorCategory
            category_item = QTreeWidgetItem()
            category_item.setData(0, Qt.ItemDataRole.UserRole, category_class)
            category_item.setData(0, Qt.ItemDataRole.DisplayRole, category_class.TITLE)
            category_item.setFont(0, larger_font)
            self.treeWidget.addTopLevelItem(category_item)
            self.stackedWidget.addWidget(category_class)

            for node_class in nodes:
                node_class: SensorNodeInterface
                node_item = QTreeWidgetItem()
                node_item.setData(0, Qt.ItemDataRole.UserRole, node_class)
                node_item.setData(0, Qt.ItemDataRole.DisplayRole, node_class.TITLE)
                category_item.addChild(node_item)
                self.stackedWidget.addWidget(node_class)

                try:
                    category_as5311.new_sensor_data.connect(node_class.new_as5311_sensor_data)
                except AttributeError:
                    pass

                try:
                    category_as5311.offset_changed.connect(node_class.as5311_offset_changed)
                except AttributeError:
                    pass

                try:
                    node_class.zero_requested.connect(category_as5311.calibrate_zero)
                except AttributeError:
                    pass

                try:
                    category_imu.new_sensor_data.connect(node_class.new_imu_sensor_data)
                except AttributeError:
                    pass

                try:
                    category_pressure.new_sensor_data.connect(node_class.new_pressure_sensor_data)
                except AttributeError:
                    pass

        self.treeWidget.expandAll()
        self.treeWidget.itemSelectionChanged.connect(self.index_changed)
        self.checkBox.clicked.connect(self.checkbox_clicked)

        self.axis_sensor_suppression = None
        self._last_suppression = 0.0

        self._suppression_display_timer = QTimer()
        self._suppression_display_timer.setInterval(200)
        self._suppression_display_timer.timeout.connect(self._refresh_suppression_display)
        self._suppression_display_timer.start()

        self.index_changed()
        self.refresh_labels()

    def index_changed(self):
        # Update the description, enabled button and display widget
        # to those of the currently selected tree item.
        index = self.treeWidget.currentIndex()
        widget = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if isinstance(widget, QWidget):
            if isinstance(widget, SensorCategory):
                self.stackedWidget.setCurrentWidget(widget)
                self.checkBox.setEnabled(False)
            else:
                # switch to the corresponding widget
                self.stackedWidget.setCurrentWidget(widget)
                self.checkBox.setChecked(widget.is_node_enabled())
                self.checkBox.setEnabled(True)
        else:
            self.stackedWidget.setCurrentWidget(self.page_empty)
            self.checkBox.setChecked(False)
            self.checkBox.setEnabled(False)

        try:
            self.textBrowser.setText(widget.DESCRIPTION)
        except AttributeError:
            self.textBrowser.setText('')

    def refresh_labels(self):
        # update all the enabled labels in the tree
        for category_index in range(self.treeWidget.topLevelItemCount()):
            category = self.treeWidget.topLevelItem(category_index)
            # category_widget = category.data(0, Qt.ItemDataRole.UserRole)
            for node_index in range(category.childCount()):
                node = category.child(node_index)
                node_widget: SensorNodeInterface = node.data(0, Qt.ItemDataRole.UserRole)
                if node_widget.is_node_enabled():
                    node.setData(1, Qt.ItemDataRole.DisplayRole, 'enabled')
                else:
                    node.setData(1, Qt.ItemDataRole.DisplayRole, '')

    def checkbox_clicked(self):
        items = self.treeWidget.selectedItems()
        if len(items):
            node = items[0].data(0, Qt.ItemDataRole.UserRole)
            try:
                if self.checkBox.isChecked():
                    node.enable_node()
                else:
                    node.disable_node()
            except AttributeError:
                self.checkBox.setChecked(False)

        self.refresh_labels()

    def set_sensor_suppression_axis(self, axis):
        self.axis_sensor_suppression = axis

    def _refresh_suppression_display(self):
        suppression = self._last_suppression
        zero_available = self.category_as5311.can_calibrate_zero()
        for category_label, nodes in self.structure.items():
            for node in nodes:
                node.update_suppression_display(suppression)
                try:
                    node.set_zero_calibration_available(zero_available)
                except AttributeError:
                    pass

    def process(self, parameters):
        suppression = 0.0
        if self.axis_sensor_suppression is not None:
            suppression = float(np.clip(self.axis_sensor_suppression.interpolate(time.time()), 0, 1))
        self._last_suppression = suppression

        for category_label, nodes in self.structure.items():
            for node in nodes:
                if node.is_node_enabled():
                    if suppression > 0 and 'volume' in parameters:
                        volume_before = parameters['volume']
                        node.process(parameters)
                        if volume_before > 0:
                            adjustment = parameters['volume'] / volume_before
                            suppressed_adjustment = adjustment + (1 - adjustment) * suppression
                            parameters['volume'] = volume_before * suppressed_adjustment
                    else:
                        node.process(parameters)

    def save_settings(self):
        for category_label, nodes in self.structure.items():
            category_label.save_settings()
            for node in nodes:
                node.save_settings()

    new_device_uptime = Signal(float)
    new_as5311_sensor_data_from_device = Signal(AS5311Data)
    new_as5311_sensor_data_from_network = Signal(AS5311Data)
    # device data with the zero offset applied, for sharing over websocket
    as5311_device_data_calibrated = Signal(AS5311Data)
    new_imu_sensor_data_from_device = Signal(IMUData)
    new_imu_sensor_data_from_network = Signal(IMUData)
    new_pressure_sensor_data_from_device = Signal(PressureData)
    new_pressure_sensor_data_from_network = Signal(PressureData)