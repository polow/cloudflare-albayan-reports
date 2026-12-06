from django.contrib import admin
from import_export import resources
from import_export.admin import ImportExportModelAdmin
from .models import Car, BuyerInfo, SelectedCarsOTP, SelectedCarsAccess
from import_export.admin import ImportExportMixin
# from .models import VisitorLog




class MaskedVinFilter(admin.SimpleListFilter):
    title = "VIN status"
    parameter_name = "vin_status"

    def lookups(self, request, model_admin):
        return (
            ("masked", "VIN ends with ****"),
            ("unmasked", "VIN does not end with ****"),
        )

    def queryset(self, request, queryset):
        if self.value() == "masked":
            return queryset.filter(vin__endswith="****")
        if self.value() == "unmasked":
            return queryset.exclude(vin__endswith="****")
        return queryset



class CarResource(resources.ModelResource):


    # def before_import(self, dataset, using_transactions, dry_run, **kwargs): 
    #     countrz = len(dataset)      
    #     blackList = []
    #     indexes = []
    #     for x in dataset:
    #         countrz = countrz -1
    #         print(countrz)
    #         if not Car.objects.filter(vin=x[0]).exists():
    #             blackList.append(x[0])
    #     for i in range(0, len(dataset)):
    #         print(i)
    #         row = dataset[i]
    #         if row[0] in blackList:
    #             indexes.append(i)
    #     for index in sorted(indexes, reverse=True):
    #         del dataset[index]          
    #     return dataset

    class Meta:
        model = Car
        # fields = ['vin','lot_number','seller','auction','auction_date','egn','clr','tmtp','lcy','ft','hk','mkn','slug','buyTodayBid','buyerNumber','scn','currentBid','sellerReserveMet','lotSold','saleStatus','vehicleTypeCode','odometerUOM','lotPlugAcv','la','rc','obc','orr','orr1','ord','ld','yn','ad','copartEpoch','lad','cy','at','aan','hb','ss','bndc','bnp','ts','stt','td','tgd','locCity','locState','dd','sdd','ltnte','ess','lcd','drv','vehTypDesc','bstl','SalvageId','StockNumber','Year','Make','Model','Series','InventoryType','InventorySubType','InventoryCategory','InventoryStatus','Title','TitleBrand','TitleCode','WhoCanBuy','PrimaryDamageCode','PrimaryDamageDesc','SecondaryDamageCode','SecondaryDamageDesc','LossTypeCode','LossTypeDesc','Keys','KeyFOB','StartsCode','StartsDesc','ODOValue','ODOBrand','ODOUoM','AirbagState','RunAndDrive','Name','Address','City','State','Zip','Link360','ProviderName','ProviderGroup','ProviderType','Origin','bodyStyleName','Cylinders','CylindersDesc','DriveLineTypeDesc','EngineSize','Segment','ExteriorColor','FuelTypeCode','FuelTypeDesc','FuelTypeOriginalDesc','InteriorColor','VehicleClass','Transmission','CountryOfOrigin','BranchName','decimalHighBidAmount','BranchState','Currency','TitleState','TitleStateName','EngineInformation','CatalyticConverter','minimumBidAmount','TitleSaleDoc','startCode','EstRepairCost','TitleNotes','YearMakeModelSeries','DisplLiters','auctionStatusDescription','createdDateTime','ModifiedDateTime','auctionDateTimecropped','AuctionDateTime','LastUpdated','ActualCashValue','imageH1','imageH2','imageH3','imageH4','imageH5','imageH6','imageH7','imageH8','imageH9','imageH10','imageH11','imageH12','imageH13','imageH14','imageH15','imageH16','imageL1','imageL2','imageL3','imageL4','imageL5','imageL6','imageL7','imageL8','imageL9','imageL10','imageL11','imageL12','imageL13','imageL14','imageL15','created_at','updated_at']
        import_id_fields = ['yn']
        exclude = ('id',)


# @admin.register(VisitorLog)
# class VisitorLogAdmin(admin.ModelAdmin):
#     list_display = ("ip_address", "path", "user", "timestamp")
#     list_filter = ("timestamp", "path")
#     search_fields = ("ip_address", "user__username")


class AuctionAdmin(ImportExportMixin, admin.ModelAdmin):
    resource_class = CarResource
    list_display = ("id", "vin", "lot_number", "mkn", "modelGroup", "lcy", "is_featured")
    list_filter = ("is_featured", "auction", MaskedVinFilter)
    list_editable = ("is_featured",)
    search_fields = ("vin", "lot_number", "mkn", "modelGroup", "slug")

    # Override of ImportExportMixin.get_export_queryset
    # Filter export to exclude Products where is_active is false
    # def get_export_queryset(self, request):
    #         return Car.objects.all().exclude(vin=None,lotSold=True,auction='Copart')

# ______________________

# class CarAdmin(ImportExportModelAdmin):
#     resource_classes = [CarResource]


admin.site.register(Car, AuctionAdmin)
admin.site.register(BuyerInfo)


@admin.register(SelectedCarsOTP)
class SelectedCarsOTPAdmin(admin.ModelAdmin):
    list_display = ("valid_date", "code", "created_by", "created_at")
    list_filter = ("valid_date",)
    search_fields = ("code",)
    ordering = ("-valid_date",)
    readonly_fields = ("created_at",)


@admin.register(SelectedCarsAccess)
class SelectedCarsAccessAdmin(admin.ModelAdmin):
    list_display = ("attempted_at", "ip_address", "success", "code_tried", "user_agent")
    list_filter = ("success", "attempted_at")
    search_fields = ("ip_address", "code_tried", "user_agent")
    ordering = ("-attempted_at",)
    readonly_fields = ("attempted_at", "ip_address", "user_agent", "code_tried", "success")

# --------------------

# class PostImageAdmin(admin.StackedInline):
#     model = Images
 
# @admin.register(Car)
# class PostAdmin(admin.ModelAdmin):
#     inlines = [PostImageAdmin]
 
#     class Meta:
#        model = Car
 
# @admin.register(Images)
# class PostImageAdmin(admin.ModelAdmin):
#     pass

# admin.site.register(Car)

# --------------

# class CarAdmin(admin.ModelAdmin):
#     list_filter =  (
#         ("vin", admin.EmptyFieldListFilter),
#     )
# admin.site.register(Car, CarAdmin)
# admin.site.register(BuyerInfo)

# ----------------