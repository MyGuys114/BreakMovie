# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'render.ui'
##
## Created by: Qt User Interface Compiler version 6.11.1
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QComboBox,
    QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSizePolicy, QSlider, QSpinBox, QVBoxLayout,
    QWidget)

class Ui_RenderDialog(object):
    def setupUi(self, RenderDialog):
        if not RenderDialog.objectName():
            RenderDialog.setObjectName(u"RenderDialog")
        RenderDialog.resize(560, 360)
        self.rootLayout = QVBoxLayout(RenderDialog)
        self.rootLayout.setObjectName(u"rootLayout")
        self.formLayout = QFormLayout()
        self.formLayout.setObjectName(u"formLayout")
        self.outputLabel = QLabel(RenderDialog)
        self.outputLabel.setObjectName(u"outputLabel")

        self.formLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.outputLabel)

        self.outputRow = QHBoxLayout()
        self.outputRow.setObjectName(u"outputRow")
        self.pathEdit = QLineEdit(RenderDialog)
        self.pathEdit.setObjectName(u"pathEdit")

        self.outputRow.addWidget(self.pathEdit)

        self.browseButton = QPushButton(RenderDialog)
        self.browseButton.setObjectName(u"browseButton")

        self.outputRow.addWidget(self.browseButton)


        self.formLayout.setLayout(0, QFormLayout.ItemRole.FieldRole, self.outputRow)

        self.widthLabel = QLabel(RenderDialog)
        self.widthLabel.setObjectName(u"widthLabel")

        self.formLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.widthLabel)

        self.sizeRow = QHBoxLayout()
        self.sizeRow.setObjectName(u"sizeRow")
        self.widthSpin = QSpinBox(RenderDialog)
        self.widthSpin.setObjectName(u"widthSpin")

        self.sizeRow.addWidget(self.widthSpin)

        self.heightLabel = QLabel(RenderDialog)
        self.heightLabel.setObjectName(u"heightLabel")

        self.sizeRow.addWidget(self.heightLabel)

        self.heightSpin = QSpinBox(RenderDialog)
        self.heightSpin.setObjectName(u"heightSpin")

        self.sizeRow.addWidget(self.heightSpin)


        self.formLayout.setLayout(1, QFormLayout.ItemRole.FieldRole, self.sizeRow)

        self.fpsLabel = QLabel(RenderDialog)
        self.fpsLabel.setObjectName(u"fpsLabel")

        self.formLayout.setWidget(2, QFormLayout.ItemRole.LabelRole, self.fpsLabel)

        self.fpsSpin = QDoubleSpinBox(RenderDialog)
        self.fpsSpin.setObjectName(u"fpsSpin")

        self.formLayout.setWidget(2, QFormLayout.ItemRole.FieldRole, self.fpsSpin)

        self.qualityLabel = QLabel(RenderDialog)
        self.qualityLabel.setObjectName(u"qualityLabel")

        self.formLayout.setWidget(3, QFormLayout.ItemRole.LabelRole, self.qualityLabel)

        self.qualityRow = QHBoxLayout()
        self.qualityRow.setObjectName(u"qualityRow")
        self.qualitySlider = QSlider(RenderDialog)
        self.qualitySlider.setObjectName(u"qualitySlider")
        self.qualitySlider.setOrientation(Qt.Horizontal)

        self.qualityRow.addWidget(self.qualitySlider)

        self.qualitySpin = QSpinBox(RenderDialog)
        self.qualitySpin.setObjectName(u"qualitySpin")

        self.qualityRow.addWidget(self.qualitySpin)


        self.formLayout.setLayout(3, QFormLayout.ItemRole.FieldRole, self.qualityRow)

        self.codecLabel = QLabel(RenderDialog)
        self.codecLabel.setObjectName(u"codecLabel")

        self.formLayout.setWidget(4, QFormLayout.ItemRole.LabelRole, self.codecLabel)

        self.codecCombo = QComboBox(RenderDialog)
        self.codecCombo.setObjectName(u"codecCombo")

        self.formLayout.setWidget(4, QFormLayout.ItemRole.FieldRole, self.codecCombo)

        self.audioLabel = QLabel(RenderDialog)
        self.audioLabel.setObjectName(u"audioLabel")

        self.formLayout.setWidget(5, QFormLayout.ItemRole.LabelRole, self.audioLabel)

        self.audioCheck = QCheckBox(RenderDialog)
        self.audioCheck.setObjectName(u"audioCheck")

        self.formLayout.setWidget(5, QFormLayout.ItemRole.FieldRole, self.audioCheck)

        self.estimateLabel = QLabel(RenderDialog)
        self.estimateLabel.setObjectName(u"estimateLabel")

        self.formLayout.setWidget(6, QFormLayout.ItemRole.SpanningRole, self.estimateLabel)


        self.rootLayout.addLayout(self.formLayout)

        self.buttonBox = QDialogButtonBox(RenderDialog)
        self.buttonBox.setObjectName(u"buttonBox")
        self.buttonBox.setStandardButtons(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)

        self.rootLayout.addWidget(self.buttonBox)


        self.retranslateUi(RenderDialog)
        self.buttonBox.accepted.connect(RenderDialog.accept)
        self.buttonBox.rejected.connect(RenderDialog.reject)

        QMetaObject.connectSlotsByName(RenderDialog)
    # setupUi

    def retranslateUi(self, RenderDialog):
        RenderDialog.setWindowTitle(QCoreApplication.translate("RenderDialog", u"Export settings", None))
        self.outputLabel.setText(QCoreApplication.translate("RenderDialog", u"Output", None))
        self.browseButton.setText(QCoreApplication.translate("RenderDialog", u"Browse...", None))
        self.widthLabel.setText(QCoreApplication.translate("RenderDialog", u"Width", None))
        self.heightLabel.setText(QCoreApplication.translate("RenderDialog", u"Height", None))
        self.fpsLabel.setText(QCoreApplication.translate("RenderDialog", u"fps", None))
        self.qualityLabel.setText(QCoreApplication.translate("RenderDialog", u"Quality", None))
        self.codecLabel.setText(QCoreApplication.translate("RenderDialog", u"Format", None))
        self.audioLabel.setText(QCoreApplication.translate("RenderDialog", u"Audio", None))
        self.audioCheck.setText(QCoreApplication.translate("RenderDialog", u"Write audio", None))
        self.estimateLabel.setText("")
    # retranslateUi

