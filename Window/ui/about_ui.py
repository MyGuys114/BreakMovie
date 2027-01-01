# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'about.ui'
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
from PySide6.QtWidgets import (QAbstractButton, QApplication, QDialog, QDialogButtonBox,
    QHBoxLayout, QLabel, QSizePolicy, QSpacerItem,
    QVBoxLayout, QWidget)
try:
    from . import bkm_rc
except ImportError:
    import bkm_rc

class Ui_AboutDialog(object):
    def setupUi(self, aboutDialog):
        if not aboutDialog.objectName():
            aboutDialog.setObjectName(u"aboutDialog")
        aboutDialog.resize(520, 300)
        aboutDialog.setMinimumSize(QSize(460, 260))
        self.aboutLayout = QVBoxLayout(aboutDialog)
        self.aboutLayout.setSpacing(12)
        self.aboutLayout.setObjectName(u"aboutLayout")
        self.aboutLayout.setContentsMargins(16, 16, 16, 16)
        self.headerLayout = QHBoxLayout()
        self.headerLayout.setSpacing(16)
        self.headerLayout.setObjectName(u"headerLayout")
        self.logoLabel = QLabel(aboutDialog)
        self.logoLabel.setObjectName(u"logoLabel")
        self.logoLabel.setMinimumSize(QSize(160, 160))
        self.logoLabel.setMaximumSize(QSize(160, 160))
        self.logoLabel.setPixmap(QPixmap(u":/icons/bkm_256x256.ico"))
        self.logoLabel.setScaledContents(True)

        self.headerLayout.addWidget(self.logoLabel)

        self.infoLayout = QVBoxLayout()
        self.infoLayout.setSpacing(4)
        self.infoLayout.setObjectName(u"infoLayout")
        self.titleLabel = QLabel(aboutDialog)
        self.titleLabel.setObjectName(u"titleLabel")
        font = QFont()
        font.setFamilies([u"Adobe Gothic Std B"])
        font.setPointSize(28)
        font.setBold(True)
        self.titleLabel.setFont(font)

        self.infoLayout.addWidget(self.titleLabel)

        self.versionLabel = QLabel(aboutDialog)
        self.versionLabel.setObjectName(u"versionLabel")
        font1 = QFont()
        font1.setFamilies([u"Adobe Caslon Pro Bold"])
        font1.setBold(True)
        self.versionLabel.setFont(font1)

        self.infoLayout.addWidget(self.versionLabel)

        self.creditsLabel = QLabel(aboutDialog)
        self.creditsLabel.setObjectName(u"creditsLabel")
        font2 = QFont()
        font2.setFamilies([u"Adobe Devanagari"])
        font2.setPointSize(10)
        self.creditsLabel.setFont(font2)

        self.infoLayout.addWidget(self.creditsLabel)

        self.infoSpacer = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.infoLayout.addItem(self.infoSpacer)


        self.headerLayout.addLayout(self.infoLayout)


        self.aboutLayout.addLayout(self.headerLayout)

        self.buttonBox = QDialogButtonBox(aboutDialog)
        self.buttonBox.setObjectName(u"buttonBox")
        self.buttonBox.setOrientation(Qt.Horizontal)
        self.buttonBox.setStandardButtons(QDialogButtonBox.Ok)

        self.aboutLayout.addWidget(self.buttonBox)


        self.retranslateUi(aboutDialog)
        self.buttonBox.accepted.connect(aboutDialog.accept)

        QMetaObject.connectSlotsByName(aboutDialog)
    # setupUi

    def retranslateUi(self, aboutDialog):
        aboutDialog.setWindowTitle(QCoreApplication.translate("AboutDialog", u"About BakerMovie", None))
        self.logoLabel.setText("")
        self.titleLabel.setText(QCoreApplication.translate("AboutDialog", u"BakerMovie", None))
        self.versionLabel.setText(QCoreApplication.translate("AboutDialog", u"Ver 0.1 Alpha", None))
        self.creditsLabel.setText(QCoreApplication.translate("AboutDialog", u"CREATED BY TSUNAMI 2025 - 2026", None))
    # retranslateUi


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.ui = Ui_AboutDialog()
        self.ui.setupUi(self)

