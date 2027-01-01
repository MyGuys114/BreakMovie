# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'error.ui'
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
    QLabel, QSizePolicy, QTextEdit, QVBoxLayout,
    QWidget)

class Ui_Oops(object):
    def setupUi(self, Oops):
        if not Oops.objectName():
            Oops.setObjectName(u"Oops")
        Oops.resize(620, 380)
        self.rootLayout = QVBoxLayout(Oops)
        self.rootLayout.setSpacing(10)
        self.rootLayout.setObjectName(u"rootLayout")
        self.oops = QLabel(Oops)
        self.oops.setObjectName(u"oops")
        font = QFont()
        font.setPointSize(16)
        font.setBold(True)
        self.oops.setFont(font)
        self.oops.setWordWrap(True)

        self.rootLayout.addWidget(self.oops)

        self.info = QTextEdit(Oops)
        self.info.setObjectName(u"info")
        self.info.setUndoRedoEnabled(False)
        self.info.setReadOnly(True)

        self.rootLayout.addWidget(self.info)

        self.Select = QDialogButtonBox(Oops)
        self.Select.setObjectName(u"Select")
        self.Select.setOrientation(Qt.Horizontal)
        self.Select.setStandardButtons(QDialogButtonBox.Cancel|QDialogButtonBox.Ok)

        self.rootLayout.addWidget(self.Select)


        self.retranslateUi(Oops)
        self.Select.accepted.connect(Oops.accept)
        self.Select.rejected.connect(Oops.reject)

        QMetaObject.connectSlotsByName(Oops)
    # setupUi

    def retranslateUi(self, Oops):
        Oops.setWindowTitle(QCoreApplication.translate("Oops", u"Dialog", None))
        self.oops.setText(QCoreApplication.translate("Oops", u"The operation could not be completed", None))
    # retranslateUi

