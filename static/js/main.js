// 全局JS预留文件
console.log("系统JS加载完成");
<script>
function openOrderModal(){
    const modal = document.getElementById("orderModal");
    modal.style.display = "flex";
    document.body.style.overflow = "hidden";
}

function closeModal(){
    const modal = document.getElementById("orderModal");
    modal.style.display = "none";
    document.body.style.overflow = "auto";
}

function goChange(orderSn){
    window.location.href = "/change_ticket?order_sn=" + orderSn;
}

// 点击遮罩关闭
document.getElementById("orderModal").addEventListener("click", function(e){
    if(e.target === this){
        closeModal();
    }
});
</script>
$("form").on("submit",function(e){
    let s = $("select[name='start_station']").val();
    let e = $("select[name='end_station']").val();
    if(s == e){
        alert("出发站和到达站不能相同！");
        e.preventDefault();
        return false;
    }
})