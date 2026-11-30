add_library(kdeconnect_reliabletransfer_protocol STATIC reliabletransferprotocol.cpp reliabletransferstorage.cpp)
target_link_libraries(kdeconnect_reliabletransfer_protocol PUBLIC Qt::Core)
target_include_directories(kdeconnect_reliabletransfer_protocol PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})

kdeconnect_add_plugin(kdeconnect_reliabletransfer SOURCES reliabletransferplugin.cpp)
target_link_libraries(kdeconnect_reliabletransfer
    kdeconnect_reliabletransfer_protocol
    kdeconnectcore
    Qt::Concurrent
    Qt::DBus
    KF6::GuiAddons
    KF6::I18n
)
